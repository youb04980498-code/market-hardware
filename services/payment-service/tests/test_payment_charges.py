"""Payment guards that run before any SQL, with the Orders client stubbed."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from payment_service.main import app
from payment_service.schemas.payment import PUBLIC_FIELDS, public_payment
from payment_service.services import charges

CONTRACT = Path(__file__).resolve().parents[3] / 'contracts/openapi/payments.v1.json'
ORDER = {'total_cents': 4200, 'currency': 'EUR', 'status': 'STOCK_RESERVED', 'auth_user_id': 5, 'saga': {'step': 'PAY'}}


@pytest.fixture
def no_database(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError('No transaction may open for a rejected charge')
    monkeypatch.setattr(charges.orders, 'order_context', lambda order_id: ORDER)
    monkeypatch.setattr(charges, 'transaction', fail)


def code(call):
    with pytest.raises(HTTPException) as error:
        call()
    return error.value.status_code, error.value.detail['code']


def test_public_openapi_matches_versioned_contract():
    assert app.openapi() == json.loads(CONTRACT.read_text(encoding='utf-8'))


def test_amount_must_match_the_server_calculated_total(no_database):
    body = SimpleNamespace(order_id=1, amount_cents=1, simulation='success')
    assert code(lambda: charges.charge(body)) == (409, 'AMOUNT_MISMATCH')


def test_simulation_controls_are_disabled_outside_testing(no_database, monkeypatch):
    monkeypatch.setattr(charges, 'testing_enabled', lambda: False)
    body = SimpleNamespace(order_id=1, amount_cents=None, simulation='decline')
    assert code(lambda: charges.charge(body)) == (403, 'TESTING_DISABLED')


def test_public_payment_hides_ownership_and_simulation():
    row = {k: k for k in PUBLIC_FIELDS} | {'owner_user_id': 5, 'simulation': 'decline', 'idempotency_key': 'k'}
    assert set(public_payment(row)) == set(PUBLIC_FIELDS)
