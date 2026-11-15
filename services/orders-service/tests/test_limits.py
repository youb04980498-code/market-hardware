"""Purchase limits: the database refusal becomes a precise API error; invalid periods are refused."""
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi import HTTPException

from orders_service.schemas.order import PurchaseLimit
from orders_service.services import limits


def error(call):
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, caught.value.detail['code']


def test_database_refusal_becomes_purchase_limit_error():
    class Exceeded(psycopg.errors.CheckViolation):
        def __str__(self):
            return 'Purchase limit exceeded'
    assert error(lambda: limits.database_refusal(Exceeded())) == (409, 'PURCHASE_LIMIT_EXCEEDED')
    assert limits.database_refusal(psycopg.errors.CheckViolation()) is None  # other refusals are not hidden


def test_limit_period_must_be_ordered_and_zoned():
    now = datetime.now(UTC)
    body = PurchaseLimit(product_id=1, max_quantity=2, starts_at=now, ends_at=now - timedelta(hours=1))
    assert error(lambda: limits.create(body)) == (422, 'INVALID_LIMIT_PERIOD')
    naive = PurchaseLimit(product_id=1, max_quantity=2, starts_at=datetime(2026, 11, 27), ends_at=datetime(2026, 11, 30))
    assert error(lambda: limits.create(naive)) == (422, 'INVALID_LIMIT_PERIOD')
