"""Notification rules enforced by PostgreSQL (step 21, migration 026, plus the 001/004 rules it relies on).

One negative test per rule, plus the positive path. Every probe is rolled back.
"""
import os
import sys
from itertools import count
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

DATABASE = os.environ.get('TRIGGER_TEST_DATABASE', 'market_db')
IDS = count(1)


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
    return 960_000_000 + os.getpid() % 1000 * 1000 + next(IDS)


def invoice(connection, status='ISSUED'):
    order_id = unique()
    paid = connection.execute('''INSERT INTO payments.payments(order_id,amount_cents,status,method,idempotency_key,
        owner_user_id) VALUES(%s,1000,'PENDING','SIMULATED_CARD',%s,1) RETURNING *''',
        (order_id, f'notification-rule-{order_id}')).fetchone()
    connection.execute("UPDATE payments.payments SET status='SUCCEEDED' WHERE payment_id=%s", (paid['payment_id'],))
    number = f'FA-2099-{order_id}'
    row = connection.execute('''INSERT INTO payments.invoices(order_id,payment_id,invoice_number,issued_at,total_cents,
        pdf_object_key,status) VALUES(%s,%s,%s,now(),1000,%s,'PENDING') RETURNING *''',
        (order_id, paid['payment_id'], number, f'invoices/2099/{number}.pdf')).fetchone()
    if status != 'PENDING':
        connection.execute('UPDATE payments.invoices SET status=%s WHERE invoice_id=%s', (status, row['invoice_id']))
    return row['invoice_id']


def delivery(connection, invoice_id, recipient='client@example.test', status='PENDING'):
    return connection.execute('''INSERT INTO payments.notification_deliveries(invoice_id,recipient,status)
        VALUES(%s,%s,%s) RETURNING *''', (invoice_id, recipient, status)).fetchone()


def send(connection, delivery_id):
    return connection.execute('''UPDATE payments.notification_deliveries SET status='SENT',attempts=attempts+1,
        sent_at=now() WHERE delivery_id=%s RETURNING *''', (delivery_id,)).fetchone()


def test_issued_invoice_delivery_can_be_sent(connection):
    sent = send(connection, delivery(connection, invoice(connection))['delivery_id'])
    assert sent['status'] == 'SENT' and sent['attempts'] == 1


def test_no_email_for_an_invoice_that_is_not_issued(connection):
    row = delivery(connection, invoice(connection, status='PENDING'))
    with pytest.raises(psycopg.errors.CheckViolation, match='issued invoice'):
        send(connection, row['delivery_id'])


def test_one_delivery_per_invoice_whatever_the_address(connection):
    invoice_id = invoice(connection)
    delivery(connection, invoice_id, 'first@example.test')
    with pytest.raises(psycopg.errors.UniqueViolation):
        delivery(connection, invoice_id, 'changed@example.test')


def test_sent_requires_a_date_and_an_attempt(connection):
    row = delivery(connection, invoice(connection))
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute("UPDATE payments.notification_deliveries SET status='SENT' WHERE delivery_id=%s",
                           (row['delivery_id'],))


def test_sent_delivery_is_final(connection):
    sent = send(connection, delivery(connection, invoice(connection))['delivery_id'])
    with pytest.raises(psycopg.errors.CheckViolation, match='final'):
        connection.execute("UPDATE payments.notification_deliveries SET status='PENDING' WHERE delivery_id=%s",
                           (sent['delivery_id'],))


def test_attempts_never_decrease(connection):
    row = delivery(connection, invoice(connection))
    connection.execute('UPDATE payments.notification_deliveries SET attempts=3 WHERE delivery_id=%s',
                       (row['delivery_id'],))
    with pytest.raises(psycopg.errors.CheckViolation, match='never decrease'):
        connection.execute('UPDATE payments.notification_deliveries SET attempts=0 WHERE delivery_id=%s',
                           (row['delivery_id'],))
