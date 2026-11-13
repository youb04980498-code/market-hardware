"""Calls to the Payment service (Compose service `payments`) with a service token."""
from market_common.common import remote

from ..core.config import SERVICE


def for_order(order_id):
    return remote(SERVICE, 'payments', 'GET', f'/internal/payments/order/{order_id}')['payment']


def charge(order_id, amount_cents, simulation):
    return remote(SERVICE, 'payments', 'POST', '/internal/payments',
                  {'order_id': order_id, 'amount_cents': amount_cents, 'simulation': simulation})


def refund(payment_id, amount_cents, idempotency_key):
    return remote(SERVICE, 'payments', 'POST', f'/internal/payments/{payment_id}/refund',
                  {'amount_cents': amount_cents, 'idempotency_key': idempotency_key})


def reconcile_refunds():
    return remote(SERVICE, 'payments', 'POST', '/internal/reconcile-refunds')
