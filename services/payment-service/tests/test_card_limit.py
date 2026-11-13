"""Simulated issuer limit (PAYMENT_DECLINE_ABOVE_CENTS) used to produce realistic payment declines."""
import pytest

from payment_service.core import config
from payment_service.services import charges


@pytest.mark.parametrize(('limit', 'amount', 'declined'), [
    (None, 10**9, False),       # unset: rule disabled
    ('0', 10**9, False),        # explicit 0: disabled
    ('50000', 50000, False),    # boundary is accepted
    ('50000', 50001, True),
    ('20000', 25150, True),     # EFREI example: 200 EUR card limit
    ('not-a-number', 10**9, False),
])
def test_card_limit(monkeypatch, limit, amount, declined):
    monkeypatch.setattr(config, 'env', lambda: {} if limit is None else {'PAYMENT_DECLINE_ABOVE_CENTS': limit})
    assert charges.exceeds_card_limit(amount) is declined
