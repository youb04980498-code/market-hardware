"""Business errors. market_common.create_app renders them as {"error": {...}, "correlation_id": ...}."""
from market_common.common import fail

__all__ = ['fail']
