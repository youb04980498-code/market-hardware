"""Step 20 end to end, through the gateway: a paid order gets exactly one invoice PDF, readable by its owner only.

Needs the commerce profile with Kafka enabled, the invoice worker and scripts/configure-invoices.py. Each run
creates a TEST warehouse (like the load test) and one order of 1 unit; it never touches the V3 demo data.
"""
import importlib.util
import json
import sys
import time
from argparse import Namespace
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from confluent_kafka import Producer
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

from outbox_publisher.main import envelope

BASE = 'http://127.0.0.1:8080'


def load_test():
    spec = importlib.util.spec_from_file_location('load_test', ROOT / 'scripts/load-test.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call(method, path, token=None, **kwargs):
    headers = kwargs.pop('headers', {})
    if token:
        headers['Authorization'] = 'Bearer ' + token
    return httpx.request(method, BASE + path, headers=headers, timeout=30, trust_env=False, **kwargs)


def wait(probe, seconds=90, step=1.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(step)
    return None


@pytest.fixture(scope='module')
def paid_order():
    lt = load_test()
    config = dotenv_values(ROOT / '.env')
    (owner, other), wid, _ = lt.prepare(config, Namespace(label='invoices'))
    created = call('POST', '/api/orders', owner, headers={'Idempotency-Key': str(uuid4())},
                   json={'items': [{'product_id': lt.CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid})
    assert created.status_code in (200, 201, 202), created.text
    order_id = created.json()['order_id']
    paid = wait(lambda: call('GET', f'/api/orders/{order_id}', owner).json().get('status') == 'PAID')
    assert paid, 'order not PAID: is checkout-saga running?'
    def issued():
        response = call('GET', f'/api/payments/orders/{order_id}/invoice', owner)
        return response.json() if response.status_code == 200 and response.json()['status'] == 'ISSUED' else None

    invoice = wait(issued)
    assert invoice, 'no ISSUED invoice: is invoice-worker running with KAFKA_ENABLED=1?'
    return {'order_id': order_id, 'owner': owner, 'other': other, 'invoice': invoice,
            'admin': lt.login(config, 'ADMIN')}


def test_paid_order_has_one_issued_invoice_matching_the_payment(paid_order):
    invoice = paid_order['invoice']
    assert invoice['invoice_number'].startswith('FA-')
    with db.pg() as conn:
        rows = conn.execute('''SELECT i.*, p.amount_cents, p.status AS payment_status FROM payments.invoices i
            JOIN payments.payments p USING(payment_id) WHERE i.order_id=%s''', (paid_order['order_id'],)).fetchall()
    assert len(rows) == 1
    assert rows[0]['total_cents'] == rows[0]['amount_cents'] == invoice['total_cents']
    assert rows[0]['payment_status'] == 'SUCCEEDED'


def test_invoice_ready_continues_the_checkout_correlation(paid_order):
    invoice = paid_order['invoice']
    with db.pg() as conn:
        paid = conn.execute('''SELECT event_id, correlation_id FROM payments.outbox_events
            WHERE event_type='payment.succeeded' AND aggregate_id=%s''', (str(invoice['payment_id']),)).fetchone()
        ready = conn.execute('''SELECT correlation_id, causation_id FROM payments.outbox_events
            WHERE event_type='invoice.ready' AND aggregate_id=%s''', (str(invoice['invoice_id']),)).fetchone()
    assert ready['correlation_id'] == paid['correlation_id']
    assert ready['causation_id'] == paid['event_id']


def test_owner_downloads_the_pdf(paid_order):
    invoice = paid_order['invoice']
    response = call('GET', invoice['download_path'], paid_order['owner'])
    assert response.status_code == 200
    assert response.headers['content-type'] == 'application/pdf'
    assert 'private' in response.headers['cache-control']
    assert response.content.startswith(b'%PDF-')
    assert invoice['invoice_number'].encode() in response.content
    assert f'Commande n\\260 {paid_order["order_id"]}'.encode() in response.content \
        or str(paid_order['order_id']).encode() in response.content


def test_another_customer_cannot_see_or_download_it(paid_order):
    invoice = paid_order['invoice']
    for path in (f'/api/payments/orders/{paid_order["order_id"]}/invoice', invoice['download_path']):
        response = call('GET', path, paid_order['other'])
        assert response.status_code == 404
        assert response.json()['error']['code'] == 'INVOICE_NOT_FOUND'


def test_anonymous_access_is_refused(paid_order):
    assert call('GET', paid_order['invoice']['download_path']).status_code == 401


def test_staff_can_read_it(paid_order):
    assert call('GET', paid_order['invoice']['download_path'], paid_order['admin']).status_code == 200


def test_bucket_is_not_public(paid_order):
    key = f'invoices/{paid_order["invoice"]["invoice_number"][3:7]}/{paid_order["invoice"]["invoice_number"]}.pdf'
    assert httpx.get(f'http://127.0.0.1:9000/market-invoices/{key}', timeout=10, trust_env=False).status_code == 403


def test_replaying_the_payment_event_ten_times_creates_no_second_invoice(paid_order):
    invoice = paid_order['invoice']
    with db.pg() as conn:
        row = conn.execute('''SELECT * FROM payments.outbox_events WHERE event_type='payment.succeeded'
            AND aggregate_id=%s''', (str(invoice['payment_id']),)).fetchone()
    assert row is not None
    document = envelope(row, 'payments')
    producer = Producer({'bootstrap.servers': '127.0.0.1:9092', 'acks': 'all'})
    for _ in range(10):
        producer.produce('market.payments.v1', key=row['aggregate_id'], value=json.dumps(document, default=str).encode())
    assert producer.flush(15) == 0

    def caught_up():
        with db.pg() as conn:
            lag = conn.execute('''SELECT count(*) AS n FROM monitoring.consumer_inbox
                WHERE consumer_name='invoice-worker' AND event_id=%s''', (row['event_id'],)).fetchone()['n']
        return lag == 1

    assert wait(caught_up, 30)
    time.sleep(5)  # let the worker go through the ten copies
    with db.pg() as conn:
        invoices = conn.execute('SELECT count(*) AS n FROM payments.invoices WHERE payment_id=%s',
                                (invoice['payment_id'],)).fetchone()['n']
        ready = conn.execute('''SELECT count(*) AS n FROM payments.outbox_events WHERE event_type='invoice.ready'
            AND aggregate_id=%s''', (str(invoice['invoice_id']),)).fetchone()['n']
    assert invoices == 1 and ready == 1
