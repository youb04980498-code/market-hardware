"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import fail

__all__ = ['alert_not_found', 'fail', 'not_ready']


def not_ready():
    fail(503, 'ANALYTICS_NOT_READY', 'No complete analytical release is published')


def alert_not_found():
    fail(404, 'ALERT_NOT_FOUND', 'Alert not found')
