"""Business rules enforced by the PostgreSQL triggers (step 2, migration 015).

Each rule kept by the optimisation has a negative test proving the forbidden case is still rejected,
plus the positive case that must keep working. Every probe runs inside a transaction that is rolled
back. TRIGGER_TEST_DATABASE selects the database (default market_db); the cross-connection test needs
the tracked V3 fixtures and is skipped elsewhere.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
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
    return 990_000_000 + os.getpid() % 1000 * 1000 + next(IDS)


def check_now(connection):
    connection.execute('SET CONSTRAINTS ALL IMMEDIATE')


def warehouse(connection, capacity=100):
    wid = unique()
    connection.execute("""INSERT INTO inventory.warehouses(warehouse_id,name,city,capacity_units,classification)
        VALUES(%s,%s,'Test',%s,'TEST')""", (wid, f'trigger-test-{wid}', capacity))
    return wid


def stock(connection, wid, quantity, product_id=None):
    pid = product_id or unique()
    connection.execute('INSERT INTO inventory.stock(product_id,warehouse_id,quantity) VALUES(%s,%s,%s)', (pid, wid, quantity))
    return pid


def payment(connection, amount=1000, order_id=None, status='PENDING'):
    pid, oid = unique(), order_id or unique()
    connection.execute("""INSERT INTO payments.payments(payment_id,order_id,amount_cents,status,method,idempotency_key)
        VALUES(%s,%s,%s,'PENDING','SIMULATED_CARD',%s)""", (pid, oid, amount, f'trigger-test-{pid}'))
    if status != 'PENDING':
        connection.execute('UPDATE payments.payments SET status=%s WHERE payment_id=%s', (status, pid))
    return pid, oid


def invoice(connection, payment_id, order_id, total):
    iid = unique()
    connection.execute("""INSERT INTO payments.invoices(invoice_id,order_id,payment_id,invoice_number,issued_at,total_cents,pdf_object_key,status)
        VALUES(%s,%s,%s,%s,now(),%s,'invoices/test.pdf','ISSUED')""", (iid, order_id, payment_id, f'TEST-{iid}', total))
    return iid


def rejected(connection, message, statement, parameters=()):
    with pytest.raises(psycopg.errors.CheckViolation, match=message), connection.transaction():
        connection.execute(statement, parameters)
        check_now(connection)


# Invoice <-> payment consistency (payments.check_invoice, now checked per touched row).

def test_invoice_matching_a_succeeded_payment_is_accepted(connection):
    pid, oid = payment(connection, 1000, status='SUCCEEDED')
    invoice(connection, pid, oid, 1000)
    check_now(connection)


def test_invoice_total_must_equal_payment_amount(connection):
    pid, oid = payment(connection, 1000, status='SUCCEEDED')
    with pytest.raises(psycopg.errors.CheckViolation, match='Invoice must match'), connection.transaction():
        invoice(connection, pid, oid, 999)
        check_now(connection)


def test_invoice_order_must_equal_payment_order(connection):
    pid, oid = payment(connection, 1000, status='SUCCEEDED')
    with pytest.raises(psycopg.errors.CheckViolation, match='Invoice must match'), connection.transaction():
        invoice(connection, pid, oid + 1, 1000)
        check_now(connection)


def test_invoice_on_failed_payment_is_rejected(connection):
    pid, oid = payment(connection, 1000, status='FAILED')
    with pytest.raises(psycopg.errors.CheckViolation, match='Invoice must match'), connection.transaction():
        invoice(connection, pid, oid, 1000)
        check_now(connection)


def test_payment_failing_after_its_invoice_is_rejected(connection):
    """The deferred check reads the payment as it is at commit, not when the invoice was written."""
    pid, oid = payment(connection, 1000)
    with pytest.raises(psycopg.errors.CheckViolation, match='Invoice must match'), connection.transaction():
        invoice(connection, pid, oid, 1000)
        connection.execute("UPDATE payments.payments SET status='FAILED' WHERE payment_id=%s", (pid,))
        check_now(connection)


def test_invoice_written_before_capture_is_accepted_once_captured(connection):
    pid, oid = payment(connection, 1000)
    invoice(connection, pid, oid, 1000)
    connection.execute("UPDATE payments.payments SET status='SUCCEEDED' WHERE payment_id=%s", (pid,))
    check_now(connection)


def test_refund_keeps_the_invoice_valid(connection):
    pid, oid = payment(connection, 1000, status='SUCCEEDED')
    invoice(connection, pid, oid, 1000)
    check_now(connection)
    connection.execute("UPDATE payments.payments SET status='REFUNDED' WHERE payment_id=%s", (pid,))
    check_now(connection)


# Warehouse capacity (inventory.guard_capacity, now only when the load can grow).

def test_stock_insert_beyond_capacity_is_rejected(connection):
    wid = warehouse(connection, 100)
    stock(connection, wid, 60)
    with pytest.raises(psycopg.errors.CheckViolation, match='capacity exceeded'), connection.transaction():
        stock(connection, wid, 41)


def test_restock_beyond_capacity_is_rejected(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 60)
    stock(connection, wid, 30)
    rejected(connection, 'capacity exceeded',
             'UPDATE inventory.stock SET quantity=quantity+11 WHERE product_id=%s AND warehouse_id=%s', (pid, wid))


def test_restock_up_to_capacity_is_accepted(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 60)
    connection.execute('UPDATE inventory.stock SET quantity=100 WHERE product_id=%s AND warehouse_id=%s', (pid, wid))
    check_now(connection)


def test_lowering_capacity_below_stock_is_rejected(connection):
    wid = warehouse(connection, 100)
    stock(connection, wid, 80)
    rejected(connection, 'capacity exceeded', 'UPDATE inventory.warehouses SET capacity_units=79 WHERE warehouse_id=%s', (wid,))


def test_stock_update_still_stamps_updated_at(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 10)
    connection.execute("UPDATE inventory.stock SET updated_at='2000-01-01' WHERE product_id=%s AND warehouse_id=%s", (pid, wid))
    stamped = connection.execute('SELECT updated_at > now() - interval \'1 minute\' AS fresh FROM inventory.stock '
                                 'WHERE product_id=%s AND warehouse_id=%s', (pid, wid)).fetchone()['fresh']
    assert stamped


# Reserved stock = active reservations (inventory.check_reserved).

def test_reserved_quantity_out_of_balance_is_rejected(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 10)
    rejected(connection, 'Reserved stock must equal active reservations',
             'UPDATE inventory.stock SET reserved_quantity=reserved_quantity+1 WHERE product_id=%s AND warehouse_id=%s', (pid, wid))


def test_over_reservation_is_rejected(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 2)
    rejected(connection, 'Insufficient available stock', """INSERT INTO inventory.reservations(order_id,product_id,warehouse_id,quantity,status)
        VALUES(%s,%s,%s,3,'ACTIVE')""", (unique(), pid, wid))


def test_reserve_commit_and_release_keep_the_balance(connection):
    wid = warehouse(connection, 100)
    pid = stock(connection, wid, 10)
    for final in ('COMMITTED', 'RELEASED'):
        oid = unique()
        connection.execute("""INSERT INTO inventory.reservations(order_id,product_id,warehouse_id,quantity,status)
            VALUES(%s,%s,%s,2,'ACTIVE')""", (oid, pid, wid))
        connection.execute('UPDATE inventory.reservations SET status=%s WHERE order_id=%s', (final, oid))
    check_now(connection)
    row = connection.execute('SELECT quantity,reserved_quantity FROM inventory.stock WHERE product_id=%s AND warehouse_id=%s',
                             (pid, wid)).fetchone()
    assert (row['quantity'], row['reserved_quantity']) == (8, 0)


def test_reservation_does_not_wait_for_the_warehouse_lock(connection):
    """Regression for the step-2 bottleneck: a restock holding the warehouse row no longer blocks checkouts."""
    target = connection.execute('''SELECT product_id,warehouse_id FROM inventory.stock
        WHERE warehouse_id=1 AND quantity-reserved_quantity>=1 ORDER BY product_id LIMIT 1''').fetchone()
    if DATABASE != 'market_db' or target is None:
        pytest.skip('needs the tracked V3 fixtures')
    connection.execute('SELECT 1 FROM inventory.warehouses WHERE warehouse_id=1 FOR UPDATE')

    def checkout():
        with db.pg(DATABASE) as other:
            other.execute("SET LOCAL lock_timeout='2s'")
            other.execute('SELECT inventory.create_reservation(%s,%s,%s,1)',
                          (unique(), target['product_id'], target['warehouse_id']))
            other.rollback()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(checkout).result(timeout=10)


# Audit and outbox: same rows as before for status changes, nothing for no-op updates.

def test_status_change_is_audited_and_published(connection):
    pid, _ = payment(connection, 1000)
    connection.execute("UPDATE payments.payments SET status='SUCCEEDED' WHERE payment_id=%s", (pid,))
    audit = connection.execute("""SELECT operation,old_status,new_status FROM monitoring.business_audit
        WHERE table_name='payments.payments' AND record_id=%s ORDER BY audit_id""", (str(pid),)).fetchall()
    assert [(a['operation'], a['old_status'], a['new_status']) for a in audit] == [
        ('INSERT', None, 'PENDING'), ('UPDATE', 'PENDING', 'SUCCEEDED')]
    events = connection.execute("""SELECT event_type,payload FROM payments.outbox_events
        WHERE aggregate_id=%s ORDER BY occurred_at,event_type""", (str(pid),)).fetchall()
    assert sorted(e['event_type'] for e in events) == ['payment.pending', 'payment.succeeded']
    assert all('simulation' not in e['payload'] and 'owner_user_id' not in e['payload'] for e in events)


def test_update_without_status_change_emits_no_event(connection):
    pid, _ = payment(connection, 1000)
    connection.execute('UPDATE payments.payments SET attempts=attempts+1 WHERE payment_id=%s', (pid,))
    events = connection.execute('SELECT count(*) AS n FROM payments.outbox_events WHERE aggregate_id=%s', (str(pid),)).fetchone()
    assert events['n'] == 1
