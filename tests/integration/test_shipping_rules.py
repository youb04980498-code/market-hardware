"""Shipping fee rules enforced by PostgreSQL (step 5b, migrations 023 and 024). One negative test per rule.

Rate in force since migration 023: 5.90 EUR, free from 100 EUR net of the discount. Every probe runs in a
rolled-back transaction (TRIGGER_TEST_DATABASE=<database>, default market_db).
"""
from datetime import UTC, datetime, timedelta

from test_logistics_rules import PRODUCTS
from test_logistics_rules import connection as connection  # noqa: PLC0414 -- pytest fixture re-export
from test_promo_rules import check_now, code, customer, order, redeem, rejected, unique
from test_return_rules import delivered, request, status

FEE = 590


def total_of(connection, oid):
    return connection.execute('SELECT total_cents,shipping_cents FROM orders.orders WHERE order_id=%s', (oid,)).fetchone()


# Orders (migration 023)

def test_small_cart_pays_the_fee_and_large_cart_ships_free(connection):
    small = order(connection, customer(connection), lines=((1, 4000),))
    large = order(connection, customer(connection), lines=((1, 10000),))
    check_now(connection)
    assert total_of(connection, small) == {'total_cents': 4000 + FEE, 'shipping_cents': FEE}
    assert total_of(connection, large) == {'total_cents': 10000, 'shipping_cents': 0}


def test_fee_cannot_be_forgotten(connection):
    rejected(connection, 'shipping fee does not match', lambda: order(connection, customer(connection),
                                                                       lines=((1, 4000),), shipping=0))


def test_fee_cannot_be_charged_on_a_free_delivery(connection):
    rejected(connection, 'shipping fee does not match', lambda: order(connection, customer(connection),
                                                                       lines=((1, 10000),), shipping=FEE))


def test_threshold_applies_after_the_discount(connection):
    cid = code(connection, 'PERCENT', 10)
    buyer = customer(connection)
    # 100 EUR - 10 % = 90 EUR: below the threshold, the fee is due.
    rejected(connection, 'shipping fee does not match', lambda: redeem(
        connection, cid, order(connection, buyer, discount=1000, shipping=0), buyer, 1000))


def test_total_must_include_the_fee(connection):
    def wrong_total():
        oid = unique()
        connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,shipping_cents)
            VALUES(%s,%s,'PENDING',4000,%s)""", (oid, customer(connection), FEE))
        connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,1,1,4000)', (oid,))
    rejected(connection, 'Order total does not match', wrong_total)


def test_order_without_lines_ships_nothing(connection):
    order(connection, customer(connection), lines=(), shipping=0)
    check_now(connection)
    rejected(connection, 'shipping fee does not match', lambda: order(connection, customer(connection), lines=(), shipping=FEE))


def test_fee_of_a_confirmed_order_is_immutable(connection):
    oid = order(connection, customer(connection), lines=((1, 4000),))
    check_now(connection)
    connection.execute("UPDATE orders.orders SET status='STOCK_RESERVED' WHERE order_id=%s", (oid,))
    rejected(connection, 'immutable', lambda: connection.execute(
        'UPDATE orders.orders SET shipping_cents=0, total_cents=4000 WHERE order_id=%s', (oid,)))


def test_orders_before_the_first_rate_kept_no_fee(connection):
    oid = unique()
    connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,created_at)
        VALUES(%s,%s,'PENDING',4000,'2026-01-15T10:00:00Z')""", (oid, customer(connection)))
    connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,1,1,4000)', (oid,))
    check_now(connection)  # historical orders (V3 demo, volume) predate the rate


def test_a_new_rate_never_invalidates_older_orders(connection):
    before = datetime.now(UTC) - timedelta(minutes=1)
    older = unique()
    connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,shipping_cents,created_at)
        VALUES(%s,%s,'PENDING',%s,%s,%s)""", (older, customer(connection), 4000 + FEE, FEE, before))
    connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,1,1,4000)', (older,))
    connection.execute("INSERT INTO orders.shipping_rates(valid_from,fee_cents,free_from_cents) VALUES(now(),990,20000)")
    newer = order(connection, customer(connection), lines=((1, 15000),))
    check_now(connection)
    assert total_of(connection, newer)['shipping_cents'] == 990  # the new rate for the new order, the old one kept


def test_rates_are_history(connection):
    rejected(connection, 'Shipping rates are history', lambda: connection.execute('UPDATE orders.shipping_rates SET fee_cents=0'))
    rejected(connection, 'Shipping rates are history', lambda: connection.execute('DELETE FROM orders.shipping_rates'))


# Free shipping codes

def test_free_shipping_code_waives_the_fee(connection):
    cid = code(connection, 'FREE_SHIPPING', 0)
    buyer = customer(connection)
    oid = order(connection, buyer, lines=((1, 4000),), shipping=0)
    redeem(connection, cid, oid, buyer, 0)
    check_now(connection)
    assert total_of(connection, oid) == {'total_cents': 4000, 'shipping_cents': 0}


def test_free_shipping_code_still_charged(connection):
    cid = code(connection, 'FREE_SHIPPING', 0)
    buyer = customer(connection)
    rejected(connection, 'requires a zero shipping fee', lambda: redeem(
        connection, cid, order(connection, buyer, lines=((1, 4000),)), buyer, 0))


def test_free_shipping_code_grants_no_product_discount(connection):
    cid = code(connection, 'FREE_SHIPPING', 0)
    buyer = customer(connection)
    rejected(connection, 'grants no product discount|must match', lambda: redeem(
        connection, cid, order(connection, buyer, lines=((1, 4000),), discount=500, shipping=0), buyer, 500))


def test_free_shipping_code_on_an_already_free_delivery(connection):
    cid = code(connection, 'FREE_SHIPPING', 0)
    buyer = customer(connection)
    rejected(connection, 'already free', lambda: redeem(
        connection, cid, order(connection, buyer, lines=((1, 12000),), shipping=0), buyer, 0))


def test_free_shipping_code_minimum_cart(connection):
    cid = code(connection, 'FREE_SHIPPING', 0, min_subtotal=5000)
    buyer = customer(connection)
    rejected(connection, 'minimum cart', lambda: redeem(
        connection, cid, order(connection, buyer, lines=((1, 4000),), shipping=0), buyer, 0))


def test_only_a_free_shipping_code_redeems_nothing(connection):
    cid = code(connection, 'PERCENT', 10)
    buyer = customer(connection)
    rejected(connection, 'Only a free shipping code', lambda: redeem(
        connection, cid, order(connection, buyer, lines=((1, 4000),)), buyer, 0))


def test_free_shipping_code_has_no_value(connection):
    rejected(connection, 'promo_codes_value_check', lambda: code(connection, 'FREE_SHIPPING', 500))
    rejected(connection, 'promo_codes_value_check', lambda: code(connection, 'PERCENT', 0))


# Returns (migration 024): the fee comes back with the return that completes the whole order

def received(connection, oid, sid, lines):
    rid = request(connection, oid, sid, lines=lines)
    status(connection, rid, 'APPROVED')
    connection.execute("UPDATE inventory.return_items SET disposition='SCRAP' WHERE return_id=%s", (rid,))
    status(connection, rid, 'RECEIVED')
    return rid


def test_partial_return_does_not_refund_the_fee(connection):
    oid, sid, _ = delivered(connection)  # 3 + 1 units
    rid = received(connection, oid, sid, ((PRODUCTS[0], 1),))
    rejected(connection, 'only when the whole order is returned', lambda: status(
        connection, rid, 'REFUNDED', refund_cents=10000 + FEE, shipping_refund_cents=FEE, payment_refund_id='r1'))


def test_full_return_refunds_the_fee_once(connection):
    oid, sid, _ = delivered(connection)
    first = received(connection, oid, sid, ((PRODUCTS[0], 3),))
    second = received(connection, oid, sid, ((PRODUCTS[1], 1),))
    status(connection, second, 'REFUNDED', refund_cents=10000 + FEE, shipping_refund_cents=FEE, payment_refund_id='r2')
    rejected(connection, 'refunded only once', lambda: status(
        connection, first, 'REFUNDED', refund_cents=30000 + FEE, shipping_refund_cents=FEE, payment_refund_id='r1'))
    status(connection, first, 'REFUNDED', refund_cents=30000, payment_refund_id='r1')


def test_fee_refund_is_capped(connection):
    oid, sid, _ = delivered(connection, lines=((PRODUCTS[0], 1),))
    rid = received(connection, oid, sid, ((PRODUCTS[0], 1),))
    rejected(connection, 'cannot exceed', lambda: status(
        connection, rid, 'REFUNDED', refund_cents=10000 + FEE + 1, shipping_refund_cents=FEE, payment_refund_id='r1'))


def test_fee_refund_only_with_the_refund(connection):
    oid, sid, _ = delivered(connection, lines=((PRODUCTS[0], 1),))
    rid = received(connection, oid, sid, ((PRODUCTS[0], 1),))
    rejected(connection, 'only with the refund', lambda: connection.execute(
        'UPDATE inventory.returns SET shipping_refund_cents=%s WHERE return_id=%s', (FEE, rid)))
