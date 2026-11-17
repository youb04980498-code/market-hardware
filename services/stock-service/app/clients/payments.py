"""Calls to the payment service for product returns (step 9). Stock never reads the payments schema."""
from market_common.common import remote

from ..core.config import SERVICE


def for_order(order_id):
    return remote(SERVICE, 'payments', 'GET', f'/internal/payments/order/{order_id}')['payment']


def refund(payment_id, amount_cents, key):
    """Idempotent: the same key returns the existing refund instead of paying twice."""
    return remote(SERVICE, 'payments', 'POST', f'/internal/payments/{payment_id}/refund',
                  {'amount_cents': amount_cents, 'idempotency_key': key})
