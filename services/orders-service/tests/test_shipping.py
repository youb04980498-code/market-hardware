"""Shipping fee (step 5b): computed by the server from the dated rate; the database re-checks it at commit."""
import psycopg
import pytest
from fastapi import HTTPException
from test_promotions import NOW, RATE, line, promo

from orders_service.schemas.order import Checkout, PromoCode
from orders_service.services import checkout, promotions, shipping

FREE = {'code': 'PORTOFFERT', 'code_id': 2, 'kind': 'FREE_SHIPPING', 'discount_cents': 0}


def error(call):
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, caught.value.detail['code']


def priced(monkeypatch, price, quantity=1, quote=None):
    monkeypatch.setattr(checkout.pricing, 'snapshot', lambda body: {
        'items': [line(1, price, quantity)], 'total_cents': price * quantity, 'currency': 'EUR'})
    monkeypatch.setattr(promotions, 'quote', lambda code, snapshot, user: quote)
    monkeypatch.setattr(checkout.shipping, 'current_rate', lambda: RATE)
    body = Checkout(items=[{'product_id': 1, 'quantity': quantity}], promo_code='CODE1' if quote else None)
    return checkout.priced(body, {'user_id': 1})


@pytest.mark.parametrize('subtotal,discount,expected', [
    (4000, 0, 590), (9999, 0, 590), (10000, 0, 0), (12000, 2001, 590), (12000, 2000, 0), (0, 0, 0)])
def test_fee_and_free_delivery_threshold_after_the_discount(subtotal, discount, expected):
    assert shipping.fee(RATE, subtotal, discount) == expected


def test_no_rate_means_no_fee():
    assert shipping.fee(None, 4000, 0) == 0


def test_small_cart_total_includes_the_fee(monkeypatch):
    result = priced(monkeypatch, 4000)
    assert (result['subtotal_cents'], result['shipping_cents'], result['total_cents']) == (4000, 590, 4590)
    assert result['free_shipping_from_cents'] == 10000


def test_large_cart_ships_free(monkeypatch):
    result = priced(monkeypatch, 18900)
    assert (result['shipping_cents'], result['total_cents']) == (0, 18900)


def test_discount_can_bring_the_cart_below_the_threshold(monkeypatch):
    quote = {'code': 'BF', 'code_id': 1, 'kind': 'PERCENT', 'discount_cents': 1050}
    result = priced(monkeypatch, 10500, quote=quote)
    assert (result['discount_cents'], result['shipping_cents'], result['total_cents']) == (1050, 590, 10040)


def test_free_shipping_code_waives_the_fee(monkeypatch):
    result = priced(monkeypatch, 4000, quote=FREE)
    assert (result['shipping_cents'], result['shipping_waived_cents'], result['total_cents']) == (0, 590, 4000)


def test_free_shipping_code_on_a_free_delivery_is_refused(monkeypatch):
    assert error(lambda: priced(monkeypatch, 18900, quote=FREE)) == (422, 'PROMO_NOT_APPLICABLE')


def test_free_shipping_code_grants_no_product_discount():
    assert promotions.discount_for(promo('FREE_SHIPPING', 0), [], [line(1, 4000)], NOW) == 0


@pytest.mark.parametrize('kind,value,ok', [('FREE_SHIPPING', 0, True), ('FREE_SHIPPING', 500, False),
                                           ('AMOUNT', 0, False), ('PERCENT', 0, False)])
def test_only_free_shipping_has_no_value(kind, value, ok):
    body = PromoCode(code='TEST1', kind=kind, value=value, starts_at=NOW, ends_at=NOW.replace(year=2027))
    if ok:
        return
    assert error(lambda: promotions.create(body)) == (422, 'INVALID_PROMO_VALUE')


def test_rate_changed_during_checkout_is_a_conflict():
    class Check(psycopg.errors.CheckViolation):
        def __str__(self):
            return 'Order shipping fee does not match the shipping rate'
    assert error(lambda: shipping.database_refusal(Check())) == (409, 'SHIPPING_RATE_CHANGED')
