"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import RemoteError, fail

__all__ = ['RemoteError', 'fail', 'payment_not_found']


def payment_not_found():
    fail(404, 'PAYMENT_NOT_FOUND', 'Payment not found')
