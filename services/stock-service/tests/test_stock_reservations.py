"""Stock reservation guards that run before any lock or SQL, with the Orders client stubbed."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from stock_service.main import app
from stock_service.routers import internal
from stock_service.schemas.stock import Reserve, Warehouse
from stock_service.services import reservations

CONTRACT = Path(__file__).resolve().parents[3] / 'contracts/openapi/inventory.v1.json'


def test_public_openapi_matches_versioned_contract():
    assert app.openapi() == json.loads(CONTRACT.read_text(encoding='utf-8'))


@pytest.mark.parametrize('lines', [
    [{'product_id': 1, 'warehouse_id': 1, 'quantity': 3}],
    [{'product_id': 1, 'warehouse_id': 1, 'quantity': 2}, {'product_id': 9, 'warehouse_id': 1, 'quantity': 1}],
])
def test_reservation_must_match_the_checkout_lines(monkeypatch, lines):
    def no_database(*args, **kwargs):
        raise AssertionError('No transaction may open for a mismatched reservation')
    monkeypatch.setattr(reservations.orders, 'order_context', lambda order_id: {
        'status': 'PENDING', 'items': [{'product_id': 1, 'warehouse_id': 1, 'quantity': 2}]})
    monkeypatch.setattr(reservations, 'transaction', no_database)
    with pytest.raises(HTTPException) as error:
        reservations.reserve(Reserve(order_id=7, items=lines))
    assert (error.value.status_code, error.value.detail['code']) == (409, 'ORDER_MISMATCH')


def test_unknown_reservation_action_is_not_found():
    with pytest.raises(HTTPException) as error:
        internal.internal_transition(7, 'delete')
    assert error.value.status_code == 404


def test_warehouse_classification_and_capacity_are_validated():
    with pytest.raises(ValidationError):
        Warehouse(name='W', city='Paris', capacity_units=10, classification='GUESSED')
    with pytest.raises(ValidationError):
        Warehouse(name='W', city='Paris', capacity_units=-1)
