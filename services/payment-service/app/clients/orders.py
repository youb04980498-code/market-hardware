"""Calls to the Orders service. The order total is always the server-calculated amount from Orders."""
from market_common.common import remote

from ..core.config import SERVICE


def order_context(order_id):
    return remote(SERVICE, 'orders', 'GET', f'/internal/orders/{order_id}')


def order_contact(order_id):
    """Name and e-mail of the order's customer (step 21), read from Orders, never from its tables."""
    return remote(SERVICE, 'orders', 'GET', f'/internal/orders/{order_id}/contact')


def customer_order(order_id, bearer):
    """Reads the order as the calling customer, so Orders enforces ownership."""
    return remote(SERVICE, 'orders', 'GET', f'/api/orders/{order_id}', bearer=bearer)


def resume_checkout(order_id):
    return remote(SERVICE, 'orders', 'POST', f'/internal/orders/{order_id}/resume')


def refund_status_changed(order_id):
    return remote(SERVICE, 'orders', 'POST', f'/internal/orders/{order_id}/refund-status')
