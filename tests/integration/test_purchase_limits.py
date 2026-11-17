"""Per-customer purchase limits enforced by PostgreSQL (step 4, migration 017).

Probes are rolled back; the concurrency probe commits and therefore runs only on an isolated database
(TRIGGER_TEST_DATABASE=<database>, default market_db).
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

DATABASE = os.environ.get('TRIGGER_TEST_DATABASE', 'market_db')
IDS = count(1)
NOW = datetime.now(UTC)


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


def limit(connection, product_id, max_quantity=2, starts=NOW - timedelta(days=1), ends=NOW + timedelta(days=1), active=True):
    connection.execute('''INSERT INTO orders.purchase_limits(product_id,max_quantity,starts_at,ends_at,active)
        VALUES(%s,%s,%s,%s,%s)''', (product_id, max_quantity, starts, ends, active))


def customer(connection):
    cid = unique()
    connection.execute("INSERT INTO orders.customers(customer_id,first_name,last_name,email) VALUES(%s,'L','L',%s)",
                       (cid, f'limit-{cid}@example.test'))
    return cid


def buy(connection, buyer, product_id, quantity, status='PENDING', created=None):
    oid = unique()
    shipping = connection.execute('SELECT orders.shipping_fee(%s, %s) AS fee', (created or NOW, 100 * quantity)).fetchone()['fee']
    connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,shipping_cents,created_at)
        VALUES(%s,%s,'PENDING',%s,%s,%s)""", (oid, buyer, 100 * quantity + shipping, shipping, created or NOW))
    connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,%s,%s,100)',
                       (oid, product_id, quantity))
    if status != 'PENDING':
        connection.execute('UPDATE orders.orders SET status=%s WHERE order_id=%s', (status, oid))
    return oid


def refused(connection, action):
    with pytest.raises(psycopg.errors.CheckViolation, match='Purchase limit exceeded'), connection.transaction():
        action()


def test_quantity_up_to_the_limit_is_accepted(connection):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 2)
    buy(connection, buyer, product, 1)
    buy(connection, buyer, product, 1)


def test_single_order_above_the_limit_is_refused(connection):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 2)
    refused(connection, lambda: buy(connection, buyer, product, 3))


def test_limit_counts_previous_orders_of_the_window(connection):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 2)
    buy(connection, buyer, product, 2)
    refused(connection, lambda: buy(connection, buyer, product, 1))


@pytest.mark.parametrize('status', ['PAYMENT_FAILED', 'CANCELLED'])
def test_failed_or_cancelled_orders_do_not_count(connection, status):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 2)
    buy(connection, buyer, product, 2, status=status)
    buy(connection, buyer, product, 2)


def test_orders_outside_the_window_do_not_count(connection):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 2)
    buy(connection, buyer, product, 2, created=NOW - timedelta(days=3))
    buy(connection, buyer, product, 2)


def test_limit_is_per_customer(connection):
    product = unique()
    limit(connection, product, 1)
    buy(connection, customer(connection), product, 1)
    buy(connection, customer(connection), product, 1)


def test_inactive_or_future_limits_do_not_apply(connection):
    product, buyer = unique(), customer(connection)
    limit(connection, product, 1, active=False)
    limit(connection, product, 1, starts=NOW + timedelta(days=1), ends=NOW + timedelta(days=2))
    buy(connection, buyer, product, 5)


def test_limit_terms_are_immutable(connection):
    product = unique()
    limit(connection, product, 2)
    with pytest.raises(psycopg.errors.CheckViolation, match='immutable'), connection.transaction():
        connection.execute('UPDATE orders.purchase_limits SET max_quantity=50 WHERE product_id=%s', (product,))


def test_concurrent_orders_of_one_customer_cannot_bypass_the_limit():
    """Committed probe: 10 parallel orders of 1 unit by one customer for a limit of 3 -> exactly 3."""
    if DATABASE == 'market_db':
        pytest.skip('commits rows: run with TRIGGER_TEST_DATABASE=<isolated database>')
    product = unique()
    with db.pg(DATABASE) as setup:
        limit(setup, product, 3)
        buyer = customer(setup)
        setup.commit()

    def attempt(_):
        with db.pg(DATABASE) as conn:
            try:
                with conn.transaction():
                    buy(conn, buyer, product, 1)
                return True
            except psycopg.errors.CheckViolation:
                return False
    try:
        with ThreadPoolExecutor(max_workers=10) as pool:
            assert sum(pool.map(attempt, range(10))) == 3
    finally:
        with db.pg(DATABASE) as conn, conn.transaction():
            conn.execute('SET LOCAL session_replication_role = replica')
            conn.execute('DELETE FROM orders.order_items WHERE product_id=%s', (product,))
            conn.execute('DELETE FROM orders.orders WHERE customer_id=%s', (buyer,))
            conn.execute('DELETE FROM orders.customers WHERE customer_id=%s', (buyer,))
            conn.execute('DELETE FROM orders.purchase_limits WHERE product_id=%s', (product,))
