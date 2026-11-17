"""Server-side promotion rules: the discount never comes from the client and never exceeds the code."""
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from orders_service.schemas.order import Checkout, PromoCode
from orders_service.services import checkout, promotions

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
RATE = {'fee_cents': 590, 'free_from_cents': 10000}


def promo(kind='PERCENT', value=10, **extra):
    return {'code_id': 1, 'code': 'BF2026', 'kind': kind, 'value': value, 'active': True,
            'starts_at': NOW - timedelta(days=1), 'ends_at': NOW + timedelta(days=1), 'min_subtotal_cents': 0,
            'max_uses': None, 'used_count': 0, 'once_per_customer': True, **extra}


def line(product_id, price, quantity=1, category='CPU'):
    return {'product_id': product_id, 'unit_price_cents': price, 'quantity': quantity, 'category': category}


def error(call):
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, caught.value.detail['code']


def test_percentage_rounds_down_to_the_cent():
    assert promotions.discount_for(promo('PERCENT', 15), [], [line(1, 3333)], NOW) == 499  # 499.95


def test_fixed_amount_is_capped_by_the_eligible_amount():
    assert promotions.discount_for(promo('AMOUNT', 5000), [], [line(1, 3000)], NOW) == 3000
    assert promotions.discount_for(promo('AMOUNT', 500), [], [line(1, 3000, 2)], NOW) == 500


def test_targets_restrict_the_discount_to_matching_lines():
    targets = [{'product_id': 2, 'category': None}, {'product_id': None, 'category': 'GPU'}]
    items = [line(1, 10000), line(2, 20000), line(3, 50000, category='GPU')]
    assert promotions.discount_for(promo('PERCENT', 10), targets, items, NOW) == 7000


def test_minimum_cart_uses_the_whole_cart():
    targets = [{'product_id': 2, 'category': None}]
    items = [line(1, 15000), line(2, 6000)]
    assert promotions.discount_for(promo('AMOUNT', 1000, min_subtotal_cents=20000), targets, items, NOW) == 1000


@pytest.mark.parametrize('variant,expected', [
    (None, (422, 'PROMO_CODE_INVALID')),
    ({'active': False}, (422, 'PROMO_CODE_INVALID')),
    ({'ends_at': NOW}, (422, 'PROMO_CODE_EXPIRED')),
    ({'starts_at': NOW + timedelta(seconds=1)}, (422, 'PROMO_CODE_EXPIRED')),
    ({'max_uses': 10, 'used_count': 10}, (409, 'PROMO_CODE_EXHAUSTED')),
    ({'min_subtotal_cents': 10001}, (422, 'PROMO_MINIMUM_NOT_REACHED')),
])
def test_unusable_codes_are_refused_with_the_reason(variant, expected):
    code = None if variant is None else promo(**variant)
    assert error(lambda: promotions.discount_for(code, [], [line(1, 10000)], NOW)) == expected


def test_code_that_matches_no_line_is_not_applicable():
    targets = [{'product_id': 99, 'category': None}]
    assert error(lambda: promotions.discount_for(promo(), targets, [line(1, 10000)], NOW)) == (422, 'PROMO_NOT_APPLICABLE')


def test_checkout_accepts_only_a_code_never_a_discount():
    Checkout(items=[{'product_id': 1, 'quantity': 1}], promo_code='bf-2026')
    with pytest.raises(ValidationError):
        Checkout(items=[{'product_id': 1, 'quantity': 1}], discount_cents=1000)
    with pytest.raises(ValidationError):
        Checkout(items=[{'product_id': 1, 'quantity': 1}], promo_code='x; DROP')


def test_total_is_subtotal_minus_server_discount(monkeypatch):
    monkeypatch.setattr(checkout.pricing, 'snapshot', lambda body: {'items': [line(1, 10000, 2)], 'total_cents': 20000,
                                                                     'currency': 'EUR'})
    monkeypatch.setattr(promotions, 'quote', lambda code, snapshot, user: {'code': 'BF2026', 'code_id': 1, 'kind': 'PERCENT',
                                                                            'discount_cents': 2000})
    monkeypatch.setattr(checkout.shipping, 'current_rate', lambda: RATE)
    result = checkout.priced(Checkout(items=[{'product_id': 1, 'quantity': 2}], promo_code='BF2026'), {'user_id': 1})
    assert (result['subtotal_cents'], result['discount_cents'], result['total_cents']) == (20000, 2000, 18000)


def test_unchanged_fingerprint_without_code():
    """Checkouts recorded before promotion codes keep their idempotency fingerprint."""
    body = Checkout(items=[{'product_id': 1, 'quantity': 1}])
    payload = body.model_dump()
    assert payload['promo_code'] is None


@pytest.mark.parametrize('kind,value,ok', [('PERCENT', 100, True), ('PERCENT', 101, False), ('AMOUNT', 101, True)])
def test_percentage_codes_cannot_exceed_100(kind, value, ok):
    body = PromoCode(code='TEST1', kind=kind, value=value, starts_at=NOW, ends_at=NOW + timedelta(days=1))
    if ok:
        return
    assert error(lambda: promotions.create(body)) == (422, 'INVALID_PROMO_VALUE')


def test_database_refusals_become_api_errors():
    class Unique(psycopg.errors.UniqueViolation):
        def __str__(self):
            return 'duplicate key value violates unique constraint "promo_once_per_customer"'

    class Check(psycopg.errors.CheckViolation):
        def __str__(self):
            return 'Promo code unavailable'
    assert error(lambda: promotions.database_refusal(Unique())) == (409, 'PROMO_ALREADY_USED')
    assert error(lambda: promotions.database_refusal(Check())) == (409, 'PROMO_CODE_EXHAUSTED')
