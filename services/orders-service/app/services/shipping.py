"""Shipping fee (step 5b, ADR 0019): the dated rate of orders.shipping_rates, applied to the cart net of its discount.

The database re-checks the fee at commit (migration 023) against the rate in force when the order is created;
a rate inserted between this quote and the commit is reported as SHIPPING_RATE_CHANGED (the client retries).
"""
from ..core.database import transaction
from ..exceptions.errors import fail


def current_rate():
    with transaction() as conn:
        return conn.execute('''SELECT fee_cents, free_from_cents FROM orders.shipping_rates
            WHERE valid_from <= now() ORDER BY valid_from DESC LIMIT 1''').fetchone()


def fee(rate, subtotal_cents, discount_cents):
    """Fee due for this cart: 0 without a rate, without lines, or from the free-delivery threshold."""
    if rate is None or subtotal_cents <= 0:
        return 0
    free_from = rate['free_from_cents']
    return 0 if free_from is not None and subtotal_cents - discount_cents >= free_from else rate['fee_cents']


def apply(subtotal_cents, discount_cents, promo):
    """Returns the shipping fields of a priced cart. A FREE_SHIPPING code must waive a fee actually due."""
    rate = current_rate()
    due = fee(rate, subtotal_cents, discount_cents)
    waived = promo is not None and promo['kind'] == 'FREE_SHIPPING'
    if waived and due == 0:
        fail(422, 'PROMO_NOT_APPLICABLE', 'Delivery is already free for this cart')
    return {'shipping_cents': 0 if waived else due, 'shipping_waived_cents': due if waived else 0,
            'free_shipping_from_cents': rate['free_from_cents'] if rate else None}


def database_refusal(exc):
    """Maps a migration 023 refusal raised at commit to an API error (otherwise re-raises)."""
    text = str(exc)
    if 'shipping fee does not match' in text:
        fail(409, 'SHIPPING_RATE_CHANGED', 'The shipping rate changed during checkout; please retry')
    if 'delivery is already free' in text:
        fail(422, 'PROMO_NOT_APPLICABLE', 'Delivery is already free for this cart')
