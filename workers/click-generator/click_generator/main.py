"""Click generator (step 8, ADR 0017): realistic storefront sessions published to market.clickstream.v1.

Each session browses product pages, may fill a cart (at the catalogue's published prices), may start a checkout
and may place the order. Events are emitted in real time, a few seconds to a minute apart, so that Spark's
session windows close them like real shoppers. Defaults give about 3 abandoned carts out of 4, the usual
e-commerce order of magnitude; CLICK_BURST_FACTOR multiplies the session rate (Black Friday rush).
Messages follow contracts/events/market.clickstream.v1.schema.json with source="generator".

Usage: python -m click_generator.main [--sessions-per-second 0.5] [--duration 600] [--seed 1]
"""
import argparse
import heapq
import json
import logging
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx

LOG = logging.getLogger('click-generator')
HEARTBEAT = Path('/tmp/click-generator-heartbeat')
CATALOGUE_QUERY = '{products(page:%d,pageSize:100){items{productId priceCents} hasNext}}'
# Funnel: share of sessions adding to the cart, of carts reaching checkout, of checkouts placing the order.
CART, CHECKOUT, ORDER = 0.35, 0.45, 0.55


def catalogue(url, pages=5):
    products = []
    with httpx.Client(timeout=20, trust_env=False) as client:
        for page in range(1, pages + 1):
            data = client.post(url, json={'query': CATALOGUE_QUERY % page}).json()['data']['products']
            products += [(int(p['productId']), int(p['priceCents'])) for p in data['items']]
            if not data['hasNext']:
                break
    if not products:
        raise SystemExit('Catalogue empty: nothing to browse')
    return products


def session_plan(rng, products, start, user_ids):
    """(delay in seconds, event fields) of one shopping session."""
    sid = str(UUID(int=rng.getrandbits(128), version=4))
    user = rng.choice(user_ids) if user_ids and rng.random() < 0.3 else None
    at, plan = start, []

    def step(kind, **fields):
        nonlocal at
        at += rng.uniform(4, 60)
        plan.append((at, {'event_type': kind, 'session_id': sid, 'user_id': user, **fields}))

    viewed = rng.sample(products, k=min(len(products), rng.randint(1, 8)))
    for pid, _ in viewed:
        step('product_view', product_id=pid)
    if rng.random() < CART:
        cart = rng.sample(viewed, k=rng.randint(1, min(3, len(viewed))))
        for pid, price in cart:
            step('cart_add', product_id=pid, quantity=rng.choice([1, 1, 1, 2]), unit_price_cents=price)
        if len(cart) > 1 and rng.random() < 0.2:
            pid, price = cart[-1]
            step('cart_remove', product_id=pid, quantity=1, unit_price_cents=price)
        if rng.random() < CHECKOUT:
            step('checkout_start')
            if rng.random() < ORDER:
                step('checkout_complete', order_id=rng.randint(900_000_000, 999_999_999))
    return plan


def message(rng, fields):
    now = datetime.now(UTC).isoformat()
    base = {'product_id': None, 'quantity': None, 'unit_price_cents': None, 'order_id': None}
    return {**base, **fields, 'event_id': str(UUID(int=rng.getrandbits(128), version=4)), 'version': 1,
            'occurred_at': now, 'received_at': now, 'source': 'generator'}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sessions-per-second', type=float,
                        default=float(os.environ.get('CLICK_SESSIONS_PER_SECOND', '0.5')))
    parser.add_argument('--duration', type=float, default=float(os.environ.get('CLICK_DURATION_SECONDS', '0')),
                        help='seconds of new sessions (0 = forever); started sessions are always finished')
    parser.add_argument('--seed', type=int, default=int(os.environ.get('CLICK_SEED', '20261127')))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    from confluent_kafka import Producer
    rng = random.Random(args.seed)
    rate = args.sessions_per_second * float(os.environ.get('CLICK_BURST_FACTOR', '1'))
    products = catalogue(os.environ.get('CATALOG_URL', 'http://catalog-graphql:8080/graphql'))
    users = list(range(1_000_001, 1_025_001))  # volume customers (pseudonymous internal ids)
    topic = os.environ.get('CLICKSTREAM_TOPIC', 'market.clickstream.v1')
    producer = Producer({'bootstrap.servers': os.environ.get('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092'),
                         'client.id': 'market-click-generator', 'linger.ms': 50, 'log_level': 0})
    LOG.info('Generating %.2f sessions/s over %d products', rate, len(products))
    queue, sent, began, counter = [], 0, time.time(), 0
    next_session = began
    while True:
        now = time.time()
        while rate > 0 and next_session <= now and (args.duration <= 0 or next_session - began < args.duration):
            for due, fields in session_plan(rng, products, next_session, users):
                counter += 1
                heapq.heappush(queue, (due, counter, fields))
            next_session += rng.expovariate(rate)
        while queue and queue[0][0] <= now:
            _, _, fields = heapq.heappop(queue)
            doc = message(rng, fields)
            producer.produce(topic, key=doc['session_id'], value=json.dumps(doc).encode())
            sent += 1
        producer.poll(0)
        HEARTBEAT.write_text(str(now))
        if args.duration > 0 and next_session - began >= args.duration and not queue:
            producer.flush(10)
            LOG.info('Done: %d events', sent)
            return
        time.sleep(0.2)


if __name__ == '__main__':
    main()
