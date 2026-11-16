"""Historical shopping funnel of the volume dataset (step 8): one row per day, consistent with the orders.

A year of raw click events would be tens of millions of rows; the history is kept as daily aggregates (table
clickstream_daily of the analytics database), and live events go through Kafka and Spark. Each day starts from
the orders actually generated that day: they are the converted sessions. The scenario's conversion rate (2.5 %
of sessions, data/volume/generated/scenarios/black-friday.json) gives the sessions; about 7 carts out of 10 are
abandoned in normal times, a little fewer during promotions (urgency) but over far more visitors.

Own generator per day (seed + day): the files written before step 8 are unchanged.
"""
from __future__ import annotations

import random
from collections import defaultdict
from datetime import datetime

CONVERSION = 0.025
ABANDONMENT = {'normal': (0.68, 0.76), 'promotion': (0.62, 0.70)}
COLUMNS = ['day', 'sessions', 'product_views', 'cart_sessions', 'checkout_sessions', 'orders', 'abandoned_carts',
           'abandoned_value_cents', 'source']


def daily(data: dict, seed: int) -> list[dict]:
    per_day, value = defaultdict(int), defaultdict(int)
    for order in data['orders']:
        day = datetime.fromisoformat(order['created_at']).date()
        per_day[day] += 1
        value[day] += order['total_cents']
    rows = []
    for day in sorted(per_day):
        rng = random.Random(f'{seed}-clicks-{day.isoformat()}')
        orders = per_day[day]
        promotion = bool(data['events'].get(day, {}).get('promo'))
        abandonment = rng.uniform(*ABANDONMENT['promotion' if promotion else 'normal'])
        cart_sessions = round(orders / (1 - abandonment))
        sessions = max(cart_sessions, round(orders / (CONVERSION * rng.uniform(0.9, 1.1))))
        checkout_sessions = orders + round((cart_sessions - orders) * rng.uniform(0.25, 0.35))
        average_basket = value[day] / orders
        abandoned = cart_sessions - orders
        rows.append({
            'day': day.isoformat(), 'sessions': sessions, 'product_views': round(sessions * rng.uniform(4.5, 7.5)),
            'cart_sessions': cart_sessions, 'checkout_sessions': checkout_sessions, 'orders': orders,
            'abandoned_carts': abandoned,
            # Abandoned carts are a little smaller than paid baskets on average.
            'abandoned_value_cents': round(abandoned * average_basket * rng.uniform(0.75, 0.95)),
            'source': 'generated_history'})
    return rows


def summary(rows: list[dict]) -> dict:
    carts = sum(r['cart_sessions'] for r in rows)
    sessions = sum(r['sessions'] for r in rows)
    return {'days': len(rows), 'sessions': sessions, 'cart_sessions': carts,
            'abandoned_carts': sum(r['abandoned_carts'] for r in rows),
            'abandonment_rate': round(sum(r['abandoned_carts'] for r in rows) / carts, 4) if carts else None,
            'conversion_rate': round(sum(r['orders'] for r in rows) / sessions, 4) if sessions else None}
