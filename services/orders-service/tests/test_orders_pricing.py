"""Server-side pricing and request rules of the Orders service, with the catalogue client stubbed."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from orders_service.main import app
from orders_service.schemas.order import Checkout
from orders_service.services import checkout, pricing

CONTRACT = Path(__file__).resolve().parents[3] / 'contracts/openapi/orders.v1.json'


def product(price, currency='EUR', active=True):
    return {'productId': '1', 'sku': 'SKU', 'name': 'Part', 'priceCents': price, 'currency': currency,
            'active': active, 'publicationVersion': 3}


def stub_catalogue(monkeypatch, *products):
    calls = []

    def published(ids):
        calls.append(ids)
        return {f'p{i}': p for i, p in enumerate(products)}
    monkeypatch.setattr(pricing.catalog, 'published_products', published)
    return calls


def status_of(call):
    with pytest.raises(HTTPException) as error:
        call()
    return error.value.status_code, error.value.detail['code']


def test_public_openapi_matches_versioned_contract():
    assert app.openapi() == json.loads(CONTRACT.read_text(encoding='utf-8'))


def test_catalogue_price_wins_over_client_hint(monkeypatch):
    stub_catalogue(monkeypatch, product(12345), product(500))
    body = Checkout(items=[{'product_id': 1, 'quantity': 2, 'unit_price_cents': 1},
                           {'product_id': 2, 'quantity': 3}])
    result = pricing.snapshot(body)
    assert [line['unit_price_cents'] for line in result['items']] == [12345, 500]
    assert result['total_cents'] == 2 * 12345 + 3 * 500 and result['currency'] == 'EUR'


def test_duplicate_products_fail_before_calling_the_catalogue(monkeypatch):
    calls = stub_catalogue(monkeypatch)
    body = Checkout(items=[{'product_id': 1, 'quantity': 1}, {'product_id': 1, 'quantity': 2}])
    assert status_of(lambda: pricing.snapshot(body)) == (422, 'DUPLICATE_PRODUCT')
    assert calls == []


@pytest.mark.parametrize('products,expected', [
    ((product(100, active=False),), (422, 'PRODUCT_UNAVAILABLE')),
    ((None,), (422, 'PRODUCT_UNAVAILABLE')),
    ((product('100'),), (503, 'INVALID_CATALOGUE_PRICE')),
    ((product(100), product(100, currency='USD')), (422, 'INVALID_TOTAL')),
])
def test_unpublished_invalid_or_mixed_currency_carts_are_rejected(monkeypatch, products, expected):
    stub_catalogue(monkeypatch, *products)
    body = Checkout(items=[{'product_id': i + 1, 'quantity': 1} for i in range(len(products))])
    assert status_of(lambda: pricing.snapshot(body)) == expected


def test_checkout_rejects_non_integer_quantities_and_extra_fields():
    with pytest.raises(ValidationError):
        Checkout(items=[{'product_id': 1, 'quantity': 1.5}])
    with pytest.raises(ValidationError):
        Checkout(items=[{'product_id': 1, 'quantity': 1}], total_cents=1)


def test_pagination_is_bounded():
    assert status_of(lambda: checkout.validate_page(1, 101)) == (422, 'INVALID_PAGE')
    checkout.validate_page(10000, 100)
