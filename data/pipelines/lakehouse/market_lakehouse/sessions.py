"""Shopping-session rules of the clickstream (step 8, ADR 0017). Pure Python: no Spark, unit-tested directly.

Spark groups the events of a session (session window: closed after a period of inactivity); this module
decides what the session was. A cart is the net of additions and removals per product, valued at the last
price shown. A session is ABANDONED when something is left in its cart and no order was placed.
"""
from __future__ import annotations

from collections import OrderedDict


def net_cart(events) -> dict[int, dict]:
    """Product id -> {quantity, unit_price_cents}, in event order; lines brought back to zero disappear."""
    cart: OrderedDict[int, dict] = OrderedDict()
    for e in sorted(events, key=lambda e: e['occurred_at']):
        if e['event_type'] not in ('cart_add', 'cart_remove') or e.get('product_id') is None:
            continue
        line = cart.setdefault(e['product_id'], {'quantity': 0, 'unit_price_cents': 0})
        sign = 1 if e['event_type'] == 'cart_add' else -1
        line['quantity'] = max(0, line['quantity'] + sign * (e.get('quantity') or 0))
        if e.get('unit_price_cents') is not None:
            line['unit_price_cents'] = e['unit_price_cents']
    return {pid: line for pid, line in cart.items() if line['quantity'] > 0}


def classify(session_id, events) -> dict:
    """Summary of one closed session, matching the analytics table clickstream_sessions."""
    ordered = sorted(events, key=lambda e: e['occurred_at'])
    completed = [e for e in ordered if e['event_type'] == 'checkout_complete']
    # A placed order empties the cart: only what was added after the last completed checkout can be abandoned.
    after = ordered
    if completed:
        last = completed[-1]['occurred_at']
        after = [e for e in ordered if e['occurred_at'] > last]
    cart = net_cart(after)
    value = sum(line['quantity'] * line['unit_price_cents'] for line in cart.values())
    users = [e['user_id'] for e in ordered if e.get('user_id')]
    sources = {e.get('source', 'storefront') for e in ordered}
    return {
        'session_id': session_id,
        'user_id': users[-1] if users else None,
        'started_at': ordered[0]['occurred_at'],
        'ended_at': ordered[-1]['occurred_at'],
        'product_views': sum(e['event_type'] == 'product_view' for e in ordered),
        'cart_adds': sum(e['event_type'] == 'cart_add' for e in ordered),
        'reached_checkout': any(e['event_type'] in ('checkout_start', 'checkout_complete') for e in ordered),
        'completed': bool(completed) and value == 0,
        'order_id': completed[-1].get('order_id') if completed else None,
        'cart_value_cents': value,
        'abandoned': value > 0,
        'items': cart,
        'source': sources.pop() if len(sources) == 1 else 'mixed',
    }


def abandonment_rate(sessions) -> tuple[float | None, int]:
    """Share of sessions with a cart that were abandoned, and the number of such sessions."""
    with_cart = [s for s in sessions if s['cart_adds'] > 0]
    if not with_cart:
        return None, 0
    return sum(s['abandoned'] for s in with_cart) / len(with_cart), len(with_cart)
