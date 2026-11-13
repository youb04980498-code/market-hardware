"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import RemoteError, fail

__all__ = ['RemoteError', 'fail', 'unknown_operation']


def unknown_operation():
    fail(404, 'NOT_FOUND', 'Operation not found')
