"""Calls to the Orders service. Stock never reads orders tables; ownership and status come from this API."""
from market_common.common import remote

from ..core.config import SERVICE


def order_context(order_id):
    return remote(SERVICE, 'orders', 'GET', f'/internal/orders/{order_id}')


def expiry_decision(order_id):
    return remote(SERVICE, 'orders', 'POST', f'/internal/orders/{order_id}/expire')


def fulfilment(order_id, status):
    """Logistics reached SHIPPED or DELIVERED: Orders moves the order (idempotent)."""
    return remote(SERVICE, 'orders', 'POST', f'/internal/orders/{order_id}/fulfilment', {'status': status})
