"""Promotion codes through the real gateway (step 3): staff administration, checkout and compensation.

Reuses the Phase 4 development accounts and isolated test warehouse. Created codes are retained like
the Phase 4 test transactions. Scenarios that force a payment decline need COMMERCE_TESTING=1
(run through scripts/test-commerce.ps1 with testing enabled).
"""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request, wait_order


def new_code(c, kind='AMOUNT', value=500, max_uses=None, once=True, min_subtotal=0, categories=()):
    code = 'IT' + uuid4().hex[:10].upper()
    now = datetime.now(UTC)
    body = {'code': code, 'description': 'Integration test', 'kind': kind, 'value': value,
            'starts_at': (now - timedelta(minutes=5)).isoformat(), 'ends_at': (now + timedelta(days=1)).isoformat(),
            'min_subtotal_cents': min_subtotal, 'max_uses': max_uses, 'once_per_customer': once,
            'targets': {'categories': list(categories), 'product_ids': []}}
    created = request('POST', '/api/orders/promo-codes', c['tokens']['admin'], body, expected=(201,)).json()
    assert created['code'] == code and created['used_count'] == 0 and created['state'] == 'ACTIVE'
    return code


def listed(c, code):
    return next(p for p in request('GET', '/api/orders/promo-codes', c['tokens']['admin']).json()['items'] if p['code'] == code)


def cart(c, code=None, quantity=1):
    body = {'items': [{'product_id': 1001, 'quantity': quantity}], 'warehouse_id': c['warehouse']}
    if code:
        body['promo_code'] = code
    return body


def error_code(response):
    return response.json()['error']['code']


def test_only_staff_manage_codes(commerce):
    request('GET', '/api/orders/promo-codes', commerce['tokens']['customer'], expected=(403,))
    now = datetime.now(UTC).isoformat()
    request('POST', '/api/orders/promo-codes', commerce['tokens']['customer'],
            {'code': 'NOPE1', 'kind': 'AMOUNT', 'value': 1, 'starts_at': now, 'ends_at': now}, expected=(403,))
    code = new_code(commerce)
    duplicate = request('POST', '/api/orders/promo-codes', commerce['tokens']['admin'],
        {'code': code, 'kind': 'AMOUNT', 'value': 1, 'starts_at': now,
         'ends_at': (datetime.now(UTC) + timedelta(days=1)).isoformat()}, expected=(409,))
    assert error_code(duplicate) == 'PROMO_CODE_EXISTS'


def test_cart_preview_is_calculated_by_the_server(commerce):
    code = new_code(commerce, 'PERCENT', 10)
    preview = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(commerce, code.lower(), 2)).json()
    assert preview['promo_code'] == code
    assert preview['discount_cents'] == preview['subtotal_cents'] * 10 // 100 > 0
    assert preview['total_cents'] == preview['subtotal_cents'] - preview['discount_cents']
    assert listed(commerce, code)['used_count'] == 0  # previewing never consumes


@pytest.mark.parametrize('variant,expected', [
    ('unknown', (422, 'PROMO_CODE_INVALID')),
    ('minimum', (422, 'PROMO_MINIMUM_NOT_REACHED')),
    ('category', (422, 'PROMO_NOT_APPLICABLE')),
])
def test_unusable_codes_are_refused_before_checkout(commerce, variant, expected):
    code = {'unknown': lambda: 'UNKNOWN' + uuid4().hex[:6].upper(),
            'minimum': lambda: new_code(commerce, min_subtotal=100_000_000),
            'category': lambda: new_code(commerce, categories=('GPU',))}[variant]()
    response = request('POST', '/api/orders/cart/validate', commerce['tokens']['customer'], cart(commerce, code),
                       expected=(expected[0],))
    assert error_code(response) == expected[1]


def test_discounted_checkout_charges_the_discounted_total_once_per_customer(commerce):
    code = new_code(commerce, 'AMOUNT', 500)
    started = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code),
                      key=uuid4(), expected=(201, 202)).json()
    order = wait_order(commerce, started['order_id'], 'PAID')
    subtotal = sum(line['quantity'] * line['unit_price_cents'] for line in order['items'])
    assert order['discount_cents'] == 500 and order['total_cents'] == subtotal - 500
    assert order['promo'] == {'code': code, 'discount_cents': 500, 'status': 'ACTIVE'}
    payment = request('GET', f"/api/payments/{order['saga']['payment_id']}", commerce['tokens']['customer']).json()
    assert payment['amount_cents'] == order['total_cents']
    assert listed(commerce, code)['used_count'] == 1
    again = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code), key=uuid4(), expected=(409,))
    assert error_code(again) == 'PROMO_ALREADY_USED'


def test_exhausted_code_is_refused_to_the_next_customer(commerce):
    code = new_code(commerce, 'AMOUNT', 300, max_uses=1)
    first = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code), key=uuid4(), expected=(201, 202)).json()
    wait_order(commerce, first['order_id'], 'PAID')
    refused = request('POST', '/api/orders', commerce['tokens']['other'], cart(commerce, code), key=uuid4(), expected=(409,))
    assert error_code(refused) == 'PROMO_CODE_EXHAUSTED'
    assert listed(commerce, code)['state'] == 'EXHAUSTED'


def test_full_refund_gives_the_use_back(commerce):
    code = new_code(commerce, 'AMOUNT', 400, max_uses=1)
    started = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code), key=uuid4(), expected=(201, 202)).json()
    order = wait_order(commerce, started['order_id'], 'PAID')
    request('POST', f"/api/payments/{order['saga']['payment_id']}/refund", commerce['tokens']['admin'],
            {'amount_cents': order['total_cents']}, key=uuid4())
    refunded = request('GET', f"/api/orders/{order['order_id']}", commerce['tokens']['admin']).json()
    assert refunded['status'] == 'REFUNDED' and refunded['promo']['status'] == 'RELEASED'
    assert listed(commerce, code)['used_count'] == 0


def test_declined_payment_gives_the_use_back(commerce):
    if os.environ.get('COMMERCE_TESTING', commerce['config'].get('COMMERCE_TESTING')) != '1':
        pytest.skip('payment decline simulation needs COMMERCE_TESTING=1')
    code = new_code(commerce, 'AMOUNT', 200, max_uses=1)
    key = str(uuid4())
    request('POST', '/api/orders/testing/plans', commerce['tokens']['admin'],
            {'user_id': commerce['users']['customer']['user_id'], 'idempotency_key': key, 'simulation': 'decline'}, expected=(201,))
    started = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code), key=key, expected=(201, 202)).json()
    order = wait_order(commerce, started['order_id'], 'PAYMENT_FAILED')
    assert order['promo']['status'] == 'RELEASED'
    assert listed(commerce, code)['used_count'] == 0
    # The released use is available again, to the same customer.
    again = request('POST', '/api/orders', commerce['tokens']['customer'], cart(commerce, code), key=uuid4(), expected=(201, 202)).json()
    assert wait_order(commerce, again['order_id'], 'PAID')['promo']['status'] == 'ACTIVE'
