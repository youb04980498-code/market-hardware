"""Step 21 end to end: a paid order sends exactly one confirmation e-mail, with its invoice PDF, to Mailpit.

Needs the commerce profile with Kafka, invoice-worker and notification-worker. Each run creates a TEST
warehouse and paid orders of 1 unit (load-test journeys). Mailpit relays nothing: no e-mail leaves the machine.
The outage test pauses Mailpit (docker pause keeps its messages) and always resumes it.
"""
import importlib.util
import json
import subprocess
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
MAILPIT = 'http://127.0.0.1:8025/api/v1'
CONFIG = dotenv_values(ROOT / '.env')


def load_test():
    spec = importlib.util.spec_from_file_location('load_test', ROOT / 'scripts/load-test.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LT = load_test()


def call(method, path, token=None, **kwargs):
    headers = kwargs.pop('headers', {})
    if token:
        headers['Authorization'] = 'Bearer ' + token
    return httpx.request(method, BASE + path, headers=headers, timeout=30, trust_env=False, **kwargs)


def wait(probe, seconds=120, step=1.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(step)
    return None


def mails(invoice_number):
    response = httpx.get(MAILPIT + '/search', params={'query': f'subject:"{invoice_number}"'}, timeout=10,
                         trust_env=False)
    response.raise_for_status()
    return response.json()['messages']


def delivery(invoice_id):
    with db.pg() as conn:
        return conn.execute('SELECT * FROM payments.notification_deliveries WHERE invoice_id=%s',
                            (invoice_id,)).fetchall()


def paid_invoice(token, wid):
    created = call('POST', '/api/orders', token, headers={'Idempotency-Key': str(uuid4())},
                   json={'items': [{'product_id': LT.CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid})
    assert created.status_code in (200, 201, 202), created.text
    order_id = created.json()['order_id']

    def issued():
        response = call('GET', f'/api/payments/orders/{order_id}/invoice', token)
        return response.json() if response.status_code == 200 and response.json()['status'] == 'ISSUED' else None

    invoice = wait(issued)
    assert invoice, 'no ISSUED invoice: are checkout-saga and invoice-worker running?'
    return invoice


@pytest.fixture(scope='module')
def shop():
    (owner, _other), wid, _ = LT.prepare(CONFIG, Namespace(label='notifications'))
    return {'owner': owner, 'wid': wid}


@pytest.fixture(scope='module')
def emailed(shop):
    invoice = paid_invoice(shop['owner'], shop['wid'])
    sent = wait(lambda: [d for d in delivery(invoice['invoice_id']) if d['status'] == 'SENT'])
    assert sent, 'no SENT delivery: is notification-worker running?'
    return {'invoice': invoice, 'delivery': sent[0]}


def test_one_sent_delivery_to_the_customer(emailed):
    rows = delivery(emailed['invoice']['invoice_id'])
    assert len(rows) == 1 and rows[0]['status'] == 'SENT' and rows[0]['attempts'] == 1
    assert rows[0]['recipient'] == CONFIG['DEV_CUSTOMER_EMAIL']


def test_mailpit_received_one_message_with_the_invoice_pdf(emailed, shop):
    invoice = emailed['invoice']
    found = wait(lambda: mails(invoice['invoice_number']), 30)
    assert len(found) == 1
    message = httpx.get(f'{MAILPIT}/message/{found[0]["ID"]}', timeout=10, trust_env=False).json()
    assert [to['Address'] for to in message['To']] == [CONFIG['DEV_CUSTOMER_EMAIL']]
    assert message['MessageID'] == f'invoice-{invoice["invoice_id"]}.{invoice["invoice_number"]}@market-hardware.example'
    assert str(invoice['order_id']) in message['Subject']
    attachments = message['Attachments']
    assert [(a['FileName'], a['ContentType']) for a in attachments] == [(invoice['invoice_number'] + '.pdf', 'application/pdf')]
    attached = httpx.get(f'{MAILPIT}/message/{found[0]["ID"]}/part/{attachments[0]["PartID"]}', timeout=10,
                         trust_env=False).content
    downloaded = call('GET', invoice['download_path'], shop['owner']).content
    assert attached == downloaded and attached.startswith(b'%PDF-')


def test_invoice_api_shows_when_it_was_emailed(emailed, shop):
    invoice = call('GET', f'/api/payments/orders/{emailed["invoice"]["order_id"]}/invoice', shop['owner']).json()
    assert invoice['emailed_at'] is not None


def test_replaying_invoice_ready_ten_times_sends_no_second_email(emailed):
    invoice = emailed['invoice']
    with db.pg() as conn:
        row = conn.execute('''SELECT * FROM payments.outbox_events WHERE event_type='invoice.ready'
            AND aggregate_id=%s''', (str(invoice['invoice_id']),)).fetchone()
    producer = Producer({'bootstrap.servers': '127.0.0.1:9092', 'acks': 'all'})
    for _ in range(10):
        producer.produce('market.payments.v1', key=row['aggregate_id'],
                         value=json.dumps(envelope(row, 'payments'), default=str).encode())
    assert producer.flush(15) == 0
    time.sleep(8)
    assert len(delivery(invoice['invoice_id'])) == 1
    assert len(mails(invoice['invoice_number'])) == 1


def test_smtp_outage_is_retried_then_delivered_once(shop):
    subprocess.run(['docker', 'pause', 'market-hardware-unopim-mailpit-1'], check=True, capture_output=True)
    try:
        invoice = paid_invoice(shop['owner'], shop['wid'])
        failing = wait(lambda: [d for d in delivery(invoice['invoice_id']) if d['attempts'] >= 1 and d['last_error']], 90)
        assert failing and failing[0]['status'] == 'PENDING'
    finally:
        subprocess.run(['docker', 'unpause', 'market-hardware-unopim-mailpit-1'], check=True, capture_output=True)
    sent = wait(lambda: [d for d in delivery(invoice['invoice_id']) if d['status'] == 'SENT'], 180)
    assert sent and sent[0]['attempts'] >= 2
    assert wait(lambda: len(mails(invoice['invoice_number'])) == 1, 30)
