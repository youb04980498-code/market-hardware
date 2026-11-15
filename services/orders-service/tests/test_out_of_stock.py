"""Sold-out products are refused after cart validation, before any order or Saga exists (step 4)."""
import pytest
from fastapi import HTTPException

from orders_service.schemas.order import Checkout
from orders_service.services import checkout


def test_sold_out_product_is_refused_before_creating_an_order(monkeypatch):
    calls = []
    monkeypatch.setattr(checkout.checkout, 'prior', lambda conn, user, key: None)
    monkeypatch.setattr(checkout, 'transaction', _NoDatabase)
    monkeypatch.setattr(checkout.inventory, 'availability',
                        lambda lines: calls.append(lines) or [{'sufficient': line['product_id'] != 2} for line in lines])
    monkeypatch.setattr(checkout, 'priced', lambda body, user: {'items': [], 'promo': None})
    monkeypatch.setattr(checkout, 'record', lambda *args: pytest.fail('no order for a sold-out cart'))
    body = Checkout(items=[{'product_id': 1, 'quantity': 1}, {'product_id': 2, 'quantity': 3}], warehouse_id=104)
    with pytest.raises(HTTPException) as refused:
        checkout.create(body, 'idempotency-key-1', {'user_id': 7})
    assert (refused.value.status_code, refused.value.detail['code']) == (409, 'OUT_OF_STOCK')
    assert calls == [[{'product_id': 1, 'warehouse_id': 104, 'quantity': 1},
                      {'product_id': 2, 'warehouse_id': 104, 'quantity': 3}]]


class _NoDatabase:
    def __init__(self, *args):
        pass

    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False
