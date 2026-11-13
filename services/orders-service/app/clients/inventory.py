"""Calls to the Stock service (Compose service `inventory`) with a service token."""
from market_common.common import remote

from ..core.config import SERVICE


def availability(lines):
    return remote(SERVICE, 'inventory', 'POST', '/internal/availability', {'items': lines})['items']


def reserve(order_id, ttl_seconds, lines):
    return remote(SERVICE, 'inventory', 'POST', '/internal/reservations',
                  {'order_id': order_id, 'ttl_seconds': ttl_seconds, 'items': lines})


def confirm(order_id):
    return remote(SERVICE, 'inventory', 'POST', f'/internal/reservations/order/{order_id}/confirm')


def release(order_id):
    return remote(SERVICE, 'inventory', 'POST', f'/internal/reservations/order/{order_id}/release')


def expire_reservations():
    return remote(SERVICE, 'inventory', 'POST', '/internal/expire')
