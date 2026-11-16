"""Shopping-session rules of the clickstream (step 8): net cart, abandonment, completed orders, rate."""
from datetime import UTC, datetime, timedelta

from market_lakehouse.sessions import abandonment_rate, classify, net_cart

T0 = datetime(2026, 11, 27, 20, 0, tzinfo=UTC)


def ev(minute, kind, product=None, quantity=None, price=None, order=None, user=None):
    return {'event_type': kind, 'occurred_at': T0 + timedelta(minutes=minute), 'product_id': product,
            'quantity': quantity, 'unit_price_cents': price, 'order_id': order, 'user_id': user, 'source': 'storefront'}


def test_cart_is_the_net_of_additions_and_removals_at_the_last_price():
    cart = net_cart([ev(0, 'cart_add', 1, 2, 1000), ev(1, 'cart_add', 2, 1, 5000), ev(2, 'cart_remove', 1, 1, 1000),
                     ev(3, 'cart_remove', 2, 1, 5000), ev(4, 'cart_add', 1, 1, 900)])
    assert cart == {1: {'quantity': 2, 'unit_price_cents': 900}}


def test_a_cart_left_without_order_is_abandoned_with_its_value():
    s = classify('s1', [ev(0, 'product_view', 7), ev(1, 'cart_add', 7, 2, 45000, user=12), ev(3, 'checkout_start')])
    assert (s['abandoned'], s['completed'], s['cart_value_cents'], s['reached_checkout']) == (True, False, 90000, True)
    assert s['items'] == {7: {'quantity': 2, 'unit_price_cents': 45000}} and s['user_id'] == 12
    assert (s['started_at'], s['ended_at']) == (T0, T0 + timedelta(minutes=3))


def test_an_order_placed_is_not_an_abandonment():
    s = classify('s2', [ev(0, 'cart_add', 7, 1, 45000), ev(2, 'checkout_start'), ev(4, 'checkout_complete', order=99)])
    assert (s['abandoned'], s['completed'], s['order_id'], s['cart_value_cents']) == (False, True, 99, 0)


def test_what_is_added_after_an_order_can_still_be_abandoned():
    s = classify('s3', [ev(0, 'cart_add', 7, 1, 45000), ev(2, 'checkout_complete', order=99), ev(5, 'cart_add', 8, 1, 3000)])
    assert (s['abandoned'], s['completed'], s['order_id'], s['cart_value_cents']) == (True, False, 99, 3000)


def test_browsing_only_or_emptied_cart_is_not_abandoned():
    assert classify('s4', [ev(0, 'product_view', 7), ev(1, 'product_view', 8)])['abandoned'] is False
    emptied = classify('s5', [ev(0, 'cart_add', 7, 1, 100), ev(1, 'cart_remove', 7, 1, 100)])
    assert (emptied['abandoned'], emptied['cart_adds']) == (False, 1)


def test_events_out_of_order_are_replayed_in_time_order():
    s = classify('s6', [ev(5, 'cart_remove', 7, 1, 100), ev(0, 'cart_add', 7, 1, 100)])
    assert s['abandoned'] is False and s['started_at'] == T0


def test_abandonment_rate_counts_only_sessions_with_a_cart():
    sessions = [{'cart_adds': 1, 'abandoned': True}, {'cart_adds': 2, 'abandoned': False},
                {'cart_adds': 0, 'abandoned': False}, {'cart_adds': 1, 'abandoned': True}]
    assert abandonment_rate(sessions) == (2 / 3, 3)
    assert abandonment_rate([{'cart_adds': 0, 'abandoned': False}]) == (None, 0)
