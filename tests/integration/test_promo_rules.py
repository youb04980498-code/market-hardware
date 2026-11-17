"""Promotion-code rules enforced by PostgreSQL (step 3, migration 016).

One negative test per rule, plus the positive paths. Every probe is rolled back.
TRIGGER_TEST_DATABASE selects the database (default market_db).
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
    return 980_000_000 + os.getpid() % 1000 * 1000 + next(IDS)


def check_now(connection):
    connection.execute('SET CONSTRAINTS ALL IMMEDIATE')


def code(connection, kind='PERCENT', value=10, max_uses=None, once=True, min_subtotal=0, active=True,
         starts=NOW - timedelta(days=1), ends=NOW + timedelta(days=1)):
    cid = unique()
    connection.execute('''INSERT INTO orders.promo_codes(code_id,code,kind,value,starts_at,ends_at,min_subtotal_cents,
        max_uses,once_per_customer,active) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
        (cid, f'TEST{cid}', kind, value, starts, ends, min_subtotal, max_uses, once, active))
    return cid


def customer(connection):
    cid = unique()
    connection.execute("INSERT INTO orders.customers(customer_id,first_name,last_name,email) VALUES(%s,'T','T',%s)",
                       (cid, f'promo-{cid}@example.test'))
    return cid


def shipping_due(connection, net, at=None):
    """Shipping fee of the rate in force (migration 023): orders written here pay it like a real checkout."""
    return connection.execute('SELECT orders.shipping_fee(coalesce(%s, now()), %s) AS fee', (at, net)).fetchone()['fee']


def order(connection, customer_id, lines=((1, 10000),), discount=0, shipping=None):
    oid = unique()
    subtotal = sum(q * p for q, p in lines)
    shipping = shipping_due(connection, subtotal - discount) if shipping is None else shipping
    connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,discount_cents,shipping_cents)
        VALUES(%s,%s,'PENDING',%s,%s,%s)""", (oid, customer_id, subtotal - discount + shipping, discount, shipping))
    for index, (quantity, price) in enumerate(lines):
        connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,%s,%s,%s)',
                           (oid, 1000 + index, quantity, price))
    return oid


def redeem(connection, code_id, order_id, customer_id, discount):
    connection.execute('INSERT INTO orders.promo_redemptions(code_id,order_id,customer_id,discount_cents) VALUES(%s,%s,%s,%s)',
                       (code_id, order_id, customer_id, discount))


def used(connection, code_id):
    return connection.execute('SELECT used_count FROM orders.promo_codes WHERE code_id=%s', (code_id,)).fetchone()['used_count']


def rejected(connection, message, action):
    with pytest.raises(psycopg.Error, match=message), connection.transaction():
        action()
        check_now(connection)


def checkout(connection, code_id, discount, lines=((1, 10000),), customer_id=None):
    customer_id = customer_id or customer(connection)
    oid = order(connection, customer_id, lines, discount)
    redeem(connection, code_id, oid, customer_id, discount)
    return oid, customer_id


# Positive path

def test_valid_redemption_consumes_one_use_and_keeps_totals(connection):
    cid = code(connection, 'PERCENT', 10, max_uses=5)
    oid, _ = checkout(connection, cid, 1000)
    check_now(connection)
    assert used(connection, cid) == 1
    total = connection.execute('SELECT total_cents FROM orders.orders WHERE order_id=%s', (oid,)).fetchone()['total_cents']
    assert total == 9000 + 590  # 100 EUR - 10 %, below the free-delivery threshold: standard fee (step 5b)


def test_failed_cancelled_or_refunded_order_gives_the_use_back(connection):
    cid = code(connection, 'AMOUNT', 500, max_uses=3)
    for final in ('PAYMENT_FAILED', 'CANCELLED', 'REFUNDED'):
        oid, _ = checkout(connection, cid, 500)
        if final == 'REFUNDED':
            connection.execute("UPDATE orders.orders SET status='STOCK_RESERVED' WHERE order_id=%s", (oid,))
        connection.execute('UPDATE orders.orders SET status=%s WHERE order_id=%s', (final, oid))
        row = connection.execute('SELECT status,released_at FROM orders.promo_redemptions WHERE order_id=%s', (oid,)).fetchone()
        assert row['status'] == 'RELEASED' and row['released_at'] is not None
    check_now(connection)
    assert used(connection, cid) == 0


def test_released_use_lets_the_customer_use_the_code_again(connection):
    cid = code(connection, 'AMOUNT', 500, once=True)
    first, buyer = checkout(connection, cid, 500)
    connection.execute("UPDATE orders.orders SET status='PAYMENT_FAILED' WHERE order_id=%s", (first,))
    checkout(connection, cid, 500, customer_id=buyer)
    check_now(connection)
    assert used(connection, cid) == 1


# Negative tests: one per rule

def test_usage_limit_cannot_be_exceeded(connection):
    cid = code(connection, 'AMOUNT', 500, max_uses=1)
    checkout(connection, cid, 500)
    rejected(connection, 'Promo code unavailable', lambda: checkout(connection, cid, 500))


def test_once_per_customer(connection):
    cid = code(connection, 'AMOUNT', 500, once=True)
    _, buyer = checkout(connection, cid, 500)
    rejected(connection, 'promo_once_per_customer', lambda: checkout(connection, cid, 500, customer_id=buyer))


def test_reusable_code_allows_several_uses_by_one_customer(connection):
    cid = code(connection, 'AMOUNT', 500, once=False)
    _, buyer = checkout(connection, cid, 500)
    checkout(connection, cid, 500, customer_id=buyer)
    check_now(connection)
    assert used(connection, cid) == 2


@pytest.mark.parametrize('variant', ['inactive', 'expired', 'not_started'])
def test_unavailable_code_is_rejected(connection, variant):
    options = {'inactive': {'active': False},
               'expired': {'starts': NOW - timedelta(days=10), 'ends': NOW - timedelta(days=1)},
               'not_started': {'starts': NOW + timedelta(days=1), 'ends': NOW + timedelta(days=10)}}[variant]
    cid = code(connection, 'AMOUNT', 500, **options)
    rejected(connection, 'Promo code unavailable', lambda: checkout(connection, cid, 500))


def test_minimum_cart_is_enforced(connection):
    cid = code(connection, 'AMOUNT', 500, min_subtotal=20000)
    rejected(connection, 'minimum cart', lambda: checkout(connection, cid, 500, lines=((1, 19999),)))


@pytest.mark.parametrize('kind,value,discount,lines', [
    ('PERCENT', 10, 1001, ((1, 10000),)),     # above 10 %
    ('AMOUNT', 500, 501, ((1, 10000),)),      # above the fixed amount
    ('AMOUNT', 5000, 3001, ((1, 3000),)),     # above the cart itself
])
def test_discount_cannot_exceed_the_code_or_the_cart(connection, kind, value, discount, lines):
    cid = code(connection, kind, value)
    rejected(connection, 'exceeds the code value|total_cents_check', lambda: checkout(connection, cid, discount, lines))


def test_order_discount_must_match_its_redemption(connection):
    cid = code(connection, 'AMOUNT', 500)
    buyer = customer(connection)

    def mismatch():
        oid = order(connection, buyer, discount=400)
        redeem(connection, cid, oid, buyer, 500)
    rejected(connection, 'Order total does not match|must match its promo redemption', mismatch)


def test_discount_without_redemption_is_rejected(connection):
    buyer = customer(connection)
    rejected(connection, 'must match its promo redemption', lambda: order(connection, buyer, discount=500))


def test_codes_are_not_cumulative(connection):
    first, second = code(connection, 'AMOUNT', 500), code(connection, 'AMOUNT', 300)
    oid, buyer = checkout(connection, first, 500)
    rejected(connection, 'promo_redemptions_order_id_key', lambda: redeem(connection, second, oid, buyer, 300))


def test_redemption_must_belong_to_the_order_customer(connection):
    cid = code(connection, 'AMOUNT', 500)
    owner, other = customer(connection), customer(connection)

    def foreign():
        oid = order(connection, owner, discount=500)
        redeem(connection, cid, oid, other, 500)
    rejected(connection, 'belong to the order customer', foreign)


def test_usage_counter_cannot_be_edited_directly(connection):
    cid = code(connection, 'AMOUNT', 500)
    rejected(connection, 'only through redemptions',
             lambda: connection.execute('UPDATE orders.promo_codes SET used_count=used_count+1 WHERE code_id=%s', (cid,)))


def test_code_terms_are_immutable(connection):
    cid = code(connection, 'PERCENT', 10)
    rejected(connection, 'terms are immutable',
             lambda: connection.execute('UPDATE orders.promo_codes SET value=90 WHERE code_id=%s', (cid,)))


def test_released_redemption_cannot_be_reactivated(connection):
    cid = code(connection, 'AMOUNT', 500)
    oid, _ = checkout(connection, cid, 500)
    connection.execute("UPDATE orders.orders SET status='PAYMENT_FAILED' WHERE order_id=%s", (oid,))
    rejected(connection, 'Invalid promo redemption transition',
             lambda: connection.execute("UPDATE orders.promo_redemptions SET status='ACTIVE' WHERE order_id=%s", (oid,)))


def test_confirmed_order_discount_is_immutable(connection):
    cid = code(connection, 'AMOUNT', 500)
    oid, _ = checkout(connection, cid, 500)
    check_now(connection)
    connection.execute("UPDATE orders.orders SET status='STOCK_RESERVED' WHERE order_id=%s", (oid,))
    rejected(connection, 'immutable',
             lambda: connection.execute('UPDATE orders.orders SET discount_cents=0,total_cents=10000 WHERE order_id=%s', (oid,)))


def test_new_redemption_cannot_start_released(connection):
    cid = code(connection, 'AMOUNT', 500)
    buyer = customer(connection)

    def released():
        oid = order(connection, buyer, discount=500)
        connection.execute("""INSERT INTO orders.promo_redemptions(code_id,order_id,customer_id,discount_cents,status,released_at)
            VALUES(%s,%s,%s,500,'RELEASED',now())""", (cid, oid, buyer))
    rejected(connection, 'must start ACTIVE', released)


def test_concurrent_checkouts_never_exceed_the_limit():
    """Committed probe: 20 buyers race for a code limited to 5 uses; exactly 5 win. Cleaned up afterwards.

    Committed orders would publish outbox events, so this runs only against an isolated database
    (scripts/benchmark-promo.py measures the same race at 5 000 attempts on market_volume)."""
    if DATABASE == 'market_db':
        pytest.skip('commits rows: run with TRIGGER_TEST_DATABASE=<isolated database>')
    with db.pg(DATABASE) as setup:
        cid = code(setup, 'AMOUNT', 100, max_uses=5, once=True)
        buyers = [customer(setup) for _ in range(20)]
        setup.commit()

    def attempt(buyer):
        with db.pg(DATABASE) as conn:
            try:
                with conn.transaction():
                    checkout(conn, cid, 100, customer_id=buyer)
                return True
            except psycopg.errors.CheckViolation:
                return False
    try:
        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(attempt, buyers))
        with db.pg(DATABASE) as conn:
            assert sum(results) == 5
            assert used(conn, cid) == 5
            assert conn.execute("SELECT count(*) AS n FROM orders.promo_redemptions WHERE code_id=%s AND status='ACTIVE'",
                                (cid,)).fetchone()['n'] == 5
    finally:
        with db.pg(DATABASE) as conn, conn.transaction():
            conn.execute("SELECT set_config('market.seed_snapshot','on',true)")
            conn.execute('SET LOCAL session_replication_role = replica')
            orders = [r['order_id'] for r in conn.execute('SELECT order_id FROM orders.promo_redemptions WHERE code_id=%s', (cid,))]
            conn.execute('DELETE FROM orders.promo_redemptions WHERE code_id=%s', (cid,))
            conn.execute('DELETE FROM orders.order_items WHERE order_id = ANY(%s)', (orders,))
            conn.execute('DELETE FROM orders.orders WHERE customer_id = ANY(%s)', (buyers,))
            conn.execute('DELETE FROM orders.customers WHERE customer_id = ANY(%s)', (buyers,))
            conn.execute('DELETE FROM orders.promo_codes WHERE code_id=%s', (cid,))
