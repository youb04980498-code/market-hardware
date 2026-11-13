"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import RemoteError, fail

__all__ = ['RemoteError', 'fail', 'order_not_found', 'testing_disabled']


def order_not_found():
    fail(404, 'ORDER_NOT_FOUND', 'Order not found')


def testing_disabled():
    fail(404, 'NOT_FOUND', 'Testing controls are disabled')
