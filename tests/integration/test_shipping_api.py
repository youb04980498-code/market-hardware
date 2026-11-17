"""Shipping fees through the real gateway (step 5b): cart, checkout, payment, free-shipping code, returns.

Product 1016 (below the 100 EUR free-delivery threshold) and 1001 (above). Development accounts, isolated TEST
warehouse; created codes and orders are retained like the other commerce tests.
"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from test_logistics_api import PATH, advance, hold, tracking
from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request, wait_order

SMALL, LARGE, FEE = 1016, 1001, 590


def stocked_warehouse(c):
    wid = request('POST', '/api/inventory/warehouses', c['tokens']['admin'],
                  {'name': 'Step5b ' + str(uuid4()), 'city': 'Tests', 'capacity_units': 1000, 'classification': 'TEST'},
                  expected=(201,)).json()['warehouse_id']
    for pid in (SMALL, LARGE):
        request('POST', '/api/inventory/adjustments', c['tokens']['admin'],
                {'product_id': pid, 'warehouse_id': wid, 'delta': 20, 'reason': 'Step 5b verification'}, key=uuid4())
    return wid


def cart(wid, product, quantity=1, code=None):
    body = {'items': [{'product_id': product, 'quantity': quantity}], 'warehouse_id': wid}
    return {**body, 'promo_code': code} if code else body


def free_shipping_code(c, **extra):
    code = 'PORT' + uuid4().hex[:8].upper()
    now = datetime.now(UTC)
    body = {'code': code, 'kind': 'FREE_SHIPPING', 'starts_at': (now - timedelta(minutes=5)).isoformat(),
            'ends_at': (now + timedelta(days=1)).isoformat(), 'targets': {'categories': [], 'product_ids': []}, **extra}
    return request('POST', '/api/orders/promo-codes', c['tokens']['admin'], body, expected=(201, 422))


def paid(c, body):
    oid = request('POST', '/api/orders', c['tokens']['customer'], body, key=uuid4(), expected=(200, 201, 202)).json()['order_id']
    return wait_order(c, oid, 'PAID')


def payment_of(c, order):
    return request('GET', f"/api/payments/{order['saga']['payment_id']}", c['tokens']['admin']).json()


def deliver(c, oid):
    sid = tracking(c, oid)['shipments'][0]['shipment_id']
    hold(sid)
    advance(c, sid, 'PICKING')
    request('POST', f'/api/inventory/shipments/{sid}/pick', c['tokens']['admin'])
    for status in PATH[2:]:
        advance(c, sid, status)
    wait_order(c, oid, 'DELIVERED')


def returned(c, oid, product, quantity):
    rid = request('POST', '/api/inventory/returns', c['tokens']['customer'],
                  {'order_id': oid, 'reason': 'Ne correspond pas', 'items': [{'product_id': product, 'quantity': quantity}]},
                  expected=(201,)).json()['returns'][0]['return_id']
    request('POST', f'/api/inventory/returns/{rid}/decision', c['tokens']['admin'], {'approve': True})
    request('POST', f'/api/inventory/returns/{rid}/reception', c['tokens']['admin'],
            {'lines': [{'product_id': product, 'disposition': 'RESTOCK'}]})
    return request('POST', f'/api/inventory/returns/{rid}/refund', c['tokens']['admin']).json()


def test_small_cart_pays_the_fee_large_cart_ships_free(commerce):
    wid = stocked_warehouse(commerce)
    small = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(wid, SMALL)).json()
    assert small['shipping_cents'] == FEE and small['total_cents'] == small['subtotal_cents'] + FEE
    assert small['free_shipping_from_cents'] == 10000
    large = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(wid, LARGE)).json()
    assert large['shipping_cents'] == 0 and large['total_cents'] == large['subtotal_cents']

    order = paid(commerce, cart(wid, SMALL))
    assert order['shipping_cents'] == FEE
    assert order['total_cents'] == sum(i['quantity'] * i['unit_price_cents'] for i in order['items']) + FEE
    assert payment_of(commerce, order)['amount_cents'] == order['total_cents']  # the fee is charged


def test_free_shipping_code(commerce):
    wid = stocked_warehouse(commerce)
    assert free_shipping_code(commerce, value=500).json()['error']['code'] == 'INVALID_PROMO_VALUE'
    code = free_shipping_code(commerce).json()['code']
    refused = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(wid, LARGE, code=code),
                      expected=(422,)).json()
    assert refused['error']['code'] == 'PROMO_NOT_APPLICABLE'  # delivery already free
    quote = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(wid, SMALL, code=code)).json()
    assert (quote['shipping_cents'], quote['shipping_waived_cents'], quote['discount_cents']) == (0, FEE, 0)
    order = paid(commerce, cart(wid, SMALL, code=code))
    assert order['shipping_cents'] == 0 and order['promo']['code'] == code
    assert payment_of(commerce, order)['amount_cents'] == order['total_cents'] == order['items'][0]['unit_price_cents']


def test_shipping_fee_is_refunded_with_the_whole_order_only(commerce):
    wid = stocked_warehouse(commerce)
    order = paid(commerce, cart(wid, SMALL, quantity=2))
    oid, price = order['order_id'], order['items'][0]['unit_price_cents']
    assert order['shipping_cents'] == FEE
    deliver(commerce, oid)
    first = returned(commerce, oid, SMALL, 1)
    assert (first['refund_cents'], first['shipping_refund_cents']) == (price, 0)  # partial: no shipping
    second = returned(commerce, oid, SMALL, 1)
    assert (second['refund_cents'], second['shipping_refund_cents']) == (price + FEE, FEE)  # completes the order
    assert first['refund_cents'] + second['refund_cents'] == order['total_cents']  # everything paid comes back
    assert payment_of(commerce, order)['status'] == 'REFUNDED'
    assert wait_order(commerce, oid, 'REFUNDED')
