"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import fail


def unauthenticated():
    fail(401, 'UNAUTHENTICATED', 'Authentication failed')


def rate_limited():
    fail(429, 'RATE_LIMITED', 'Too many authentication requests')
