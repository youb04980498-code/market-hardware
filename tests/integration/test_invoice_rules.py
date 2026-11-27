"""Invoice rules enforced by PostgreSQL (step 20, migration 025, plus the rules of 001/005/015 it relies on).

One negative test per rule, plus the positive path that emits invoice.ready. Every probe is rolled back.
TRIGGER_TEST_DATABASE selects the database (default market_db).
"""
import json
import os
import sys
from itertools import count
from pathlib import Path

import psycopg
import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

DATABASE = os.environ.get('TRIGGER_TEST_DATABASE', 'market_db')
IDS = count(1)
SCHEMA = json.loads((ROOT / 'contracts/events/invoice.ready.v1.schema.json').read_text(encoding='utf-8'))


@pytest.fixture
def connection():
    connection = db.pg(DATABASE)
    connection.execute('SELECT 1')
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def unique():
    return 970_000_000 + os.getpid() % 1000 * 1000 + next(IDS)


def payment(connection, status='SUCCEEDED', amount=24_670):
    order_id = unique()
    row = connection.execute('''INSERT INTO payments.payments(order_id,amount_cents,status,method,idempotency_key,
        owner_user_id) VALUES(%s,%s,'PENDING','SIMULATED_CARD',%s,1) RETURNING *''',
        (order_id, amount, f'invoice-rule-{order_id}')).fetchone()
    return connection.execute('UPDATE payments.payments SET status=%s WHERE payment_id=%s RETURNING *',
                              (status, row['payment_id'])).fetchone()


def invoice(connection, paid, total=None, status='PENDING'):
    # Never nextval(): a sequence is not rolled back and would leave gaps in the live invoice numbering.
    number = f'FA-2099-{unique()}'
    return connection.execute('''INSERT INTO payments.invoices(order_id,payment_id,invoice_number,issued_at,
        total_cents,pdf_object_key,status) VALUES(%s,%s,%s,now(),%s,%s,%s) RETURNING *''',
        (paid['order_id'], paid['payment_id'], number, paid['amount_cents'] if total is None else total,
         f'invoices/2099/{number}.pdf', status)).fetchone()


def ready_events(connection, invoice_id):
    return connection.execute('''SELECT * FROM payments.outbox_events
        WHERE event_type='invoice.ready' AND aggregate_id=%s''', (str(invoice_id),)).fetchall()


def test_issuing_emits_exactly_one_invoice_ready_with_the_contract_payload(connection):
    row = invoice(connection, payment(connection))
    assert ready_events(connection, row['invoice_id']) == []
    connection.execute("UPDATE payments.invoices SET status='ISSUED' WHERE invoice_id=%s", (row['invoice_id'],))
    connection.execute("UPDATE payments.invoices SET last_error=NULL WHERE invoice_id=%s", (row['invoice_id'],))
    connection.execute('SET CONSTRAINTS ALL IMMEDIATE')
    events = ready_events(connection, row['invoice_id'])
    assert len(events) == 1
    payload = json.loads(json.dumps(events[0]['payload']))
    errors = list(Draft202012Validator(SCHEMA, format_checker=FormatChecker()).iter_errors(payload))
    assert errors == [], errors
    assert '@' not in json.dumps(payload)  # never the customer's e-mail
    assert events[0]['aggregate_type'] == 'invoice' and events[0]['idempotency_key'] == f'invoice:{row["invoice_id"]}'


def test_second_invoice_for_the_same_payment_is_refused(connection):
    paid = payment(connection)
    invoice(connection, paid)
    with pytest.raises(psycopg.errors.UniqueViolation):
        invoice(connection, paid)


def test_failed_payment_cannot_be_invoiced(connection):
    invoice(connection, payment(connection, status='FAILED'))
    with pytest.raises(psycopg.errors.CheckViolation, match='eligible payment'):
        connection.execute('SET CONSTRAINTS ALL IMMEDIATE')


def test_invoice_total_must_equal_the_payment(connection):
    invoice(connection, payment(connection), total=24_000)
    with pytest.raises(psycopg.errors.CheckViolation, match='eligible payment'):
        connection.execute('SET CONSTRAINTS ALL IMMEDIATE')


def test_issued_invoice_cannot_go_back_to_pending(connection):
    row = invoice(connection, payment(connection))
    connection.execute("UPDATE payments.invoices SET status='ISSUED' WHERE invoice_id=%s", (row['invoice_id'],))
    with pytest.raises(psycopg.errors.CheckViolation, match='transition'):
        connection.execute("UPDATE payments.invoices SET status='PENDING' WHERE invoice_id=%s", (row['invoice_id'],))


def test_issued_invoice_document_key_is_immutable(connection):
    row = invoice(connection, payment(connection))
    connection.execute("UPDATE payments.invoices SET status='ISSUED' WHERE invoice_id=%s", (row['invoice_id'],))
    with pytest.raises(psycopg.errors.CheckViolation, match='immutable'):
        connection.execute("UPDATE payments.invoices SET pdf_object_key='invoices/other.pdf' WHERE invoice_id=%s",
                           (row['invoice_id'],))


def test_voiding_emits_no_invoice_ready(connection):
    row = invoice(connection, payment(connection))
    connection.execute("UPDATE payments.invoices SET status='VOID' WHERE invoice_id=%s", (row['invoice_id'],))
    assert ready_events(connection, row['invoice_id']) == []


def test_payments_role_has_only_the_inbox_and_heartbeat_rights_it_needs(connection):
    rights = connection.execute('''SELECT has_table_privilege('market_payments','monitoring.consumer_inbox','INSERT') ins,
        has_table_privilege('market_payments','monitoring.consumer_inbox','DELETE') del,
        has_table_privilege('market_payments','monitoring.consumer_inbox','UPDATE') upd,
        has_table_privilege('market_payments','orders.orders','SELECT') orders''').fetchone()
    assert rights == {'ins': True, 'del': False, 'upd': False, 'orders': False}
