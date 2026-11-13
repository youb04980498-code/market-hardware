"""Generate realistic live commerce activity exclusively through the public gateway APIs.

Every order is a real checkout (catalogue snapshot, stock reservation, simulated payment,
outbox -> Kafka -> Spark), so dashboards, alerts and the lakehouse are fed by genuine
service behaviour instead of rows written directly into databases.

* Simulated customers are real accounts registered through Auth, prefixed ``sim_`` so they
  stay distinguishable from human activity. Their passwords live only in memory.
* Restocking and refunds use the existing staff account (DEV_ADMIN_* in the ignored .env).
* A ``--spike`` burst exceeds the order-spike rule (default: >= 15 orders per 5-minute window).
* Sold-out lines are cancelled by the Saga as in production; the operator then restocks them,
  which exercises low-stock alerts and their resolution.
* ``--seed`` makes the choice of customers, baskets and pacing reproducible. Service-generated
  identifiers and timestamps are, by design, not reproducible.

No credential is printed. Payment declines cannot be produced here: customer simulation controls
are rejected by design and fault injection requires the separate COMMERCE_TESTING campaign.
"""
import argparse
import random
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
FIRST = ['Lea', 'Hugo', 'Ines', 'Lucas', 'Chloe', 'Nathan', 'Sarah', 'Yanis', 'Manon', 'Adam',
         'Camille', 'Rayan', 'Jade', 'Louis', 'Lina', 'Noah', 'Emma', 'Malik', 'Zoe', 'Theo']
LAST = ['Martin', 'Bernard', 'Dubois', 'Thomas', 'Robert', 'Richard', 'Petit', 'Durand', 'Leroy',
        'Moreau', 'Simon', 'Laurent', 'Lefebvre', 'Michel', 'Garcia', 'David', 'Bertrand', 'Roux']
# Relative purchase frequency by catalogue category; unknown categories default to 1.
CATEGORY_WEIGHT = {'RAM': 5, 'SSD': 5, 'PERIPHERAL': 6, 'CPU': 3, 'GPU': 2, 'PSU': 3,
                   'MOTHERBOARD': 2, 'CASE': 2, 'COOLER': 3}
AUTH_INTERVAL = 1.1  # Seconds between auth calls: stays under the 60/minute per-IP limiter.


class Api:
    def __init__(self, base):
        self.http = httpx.Client(base_url=base, timeout=30)
        self.last_auth = 0.0

    def _auth_pause(self):
        wait = self.last_auth + AUTH_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last_auth = time.monotonic()

    def login(self, username, password):
        for attempt in range(5):
            self._auth_pause()
            r = self.http.post('/api/auth/login', json={'username': username, 'password': password})
            if r.status_code == 429:
                time.sleep(15 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()['access_token']
        raise RuntimeError('Login kept being rate limited')

    def register(self, body):
        for attempt in range(5):
            self._auth_pause()
            r = self.http.post('/api/auth/register', json=body)
            if r.status_code == 429:
                time.sleep(15 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError('Registration kept being rate limited')

    def call(self, method, path, token, **kwargs):
        headers = {'Authorization': 'Bearer ' + token, **kwargs.pop('headers', {})}
        return self.http.request(method, path, headers=headers, **kwargs)


class Actor:
    """A logged-in principal whose 15-minute access token is renewed on demand."""

    def __init__(self, api, username, password):
        self.api, self.username, self.password = api, username, password
        self.token = api.login(username, password)

    def call(self, method, path, **kwargs):
        r = self.api.call(method, path, self.token, **kwargs)
        if r.status_code == 401:
            self.token = self.api.login(self.username, self.password)
            r = self.api.call(method, path, self.token, **kwargs)
        return r


def catalogue(api):
    products, page = [], 1
    while True:
        query = 'query($page:Int!){ products(page:$page, pageSize:50) { total items { productId sku category priceCents active } } }'
        data = api.http.post('/graphql', json={'query': query, 'variables': {'page': page}}).raise_for_status().json()['data']['products']
        products += [p for p in data['items'] if p['active']]
        if page * 50 >= data['total']:
            return products
        page += 1


def basket(rng, products):
    weights = [CATEGORY_WEIGHT.get(p['category'], 1) for p in products]
    size = rng.choices([1, 2, 3, 4], weights=[45, 30, 17, 8])[0]
    chosen = {}
    while len(chosen) < size:
        p = rng.choices(products, weights=weights)[0]
        chosen[int(p['productId'])] = rng.choices([1, 2], weights=[85, 15])[0]
    return [{'product_id': pid, 'quantity': qty} for pid, qty in sorted(chosen.items())]


def schedule(rng, orders, minutes, spike):
    """Seconds offsets for each order: Poisson-like base traffic plus an optional dense burst."""
    burst = min(orders // 3, 20) if spike else 0
    base = orders - burst
    offsets = sorted(rng.uniform(0, minutes * 60) for _ in range(base))
    if burst:
        start = minutes * 60 * 0.6
        offsets += [start + rng.uniform(0, 120) for _ in range(burst)]  # >=15 orders inside 2 minutes
    return sorted(offsets)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--base-url', default='http://localhost:8080')
    parser.add_argument('--customers', type=int, default=30)
    parser.add_argument('--orders', type=int, default=200)
    parser.add_argument('--minutes', type=float, default=20, help='Spread of the base traffic')
    parser.add_argument('--spike', action='store_true', help='Add a burst that triggers the order-spike alert')
    parser.add_argument('--refund-rate', type=float, default=0.03)
    parser.add_argument('--restock', type=int, default=25, help='Units added when a line sells out')
    parser.add_argument('--seed', type=int, default=2026)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    env = dotenv_values(ROOT / '.env')
    if not env.get('DEV_ADMIN_EMAIL') or not env.get('DEV_ADMIN_PASSWORD'):
        sys.exit('DEV_ADMIN_* missing from .env: run scripts/start-commerce.ps1 first.')
    api = Api(args.base_url)
    admin = Actor(api, env['DEV_ADMIN_EMAIL'], env['DEV_ADMIN_PASSWORD'])

    products = catalogue(api)
    warehouses = [w['warehouse_id'] for w in admin.call('GET', '/api/inventory/warehouses').raise_for_status().json()['items']]
    if not products or not warehouses:
        sys.exit('No published products or operational warehouses: initialise the catalogue and inventory first.')
    print(f'{len(products)} published products, operational warehouses {warehouses}')

    run = uuid.uuid4().hex[:6]
    customers = []
    for i in range(args.customers):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        username = f'sim_{run}_{i:03d}'
        password = uuid.uuid4().hex + 'Aa1!'
        api.register({'username': username, 'email': f'{username}@example.test', 'password': password,
                      'first_name': first, 'last_name': last})
        customers.append(Actor(api, username, password))
        print(f'\rRegistered customers: {i + 1}/{args.customers}', end='', flush=True)
    print()
    # A small share of loyal customers place most orders, as in real retail traffic.
    loyalty = [rng.paretovariate(1.2) for _ in customers]

    outcomes, restocked, refunded = Counter(), Counter(), 0
    started = time.monotonic()
    for n, offset in enumerate(schedule(rng, args.orders, args.minutes, args.spike), 1):
        delay = started + offset - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        customer = rng.choices(customers, weights=loyalty)[0]
        warehouse = rng.choice(warehouses)
        body = {'items': basket(rng, products), 'warehouse_id': warehouse}
        r = customer.call('POST', '/api/orders', json=body, headers={'Idempotency-Key': 'sim-' + uuid.uuid4().hex})
        if r.status_code >= 400:
            outcomes['HTTP_' + str(r.status_code)] += 1
        else:
            order = r.json()
            outcomes[order['status']] += 1
            payment_id = (order.get('saga') or {}).get('payment_id')
            if order['status'] == 'PAID' and payment_id and rng.random() < args.refund_rate:
                refund = admin.call('POST', f'/api/payments/{payment_id}/refund', json={'amount_cents': order['total_cents']},
                                    headers={'Idempotency-Key': 'sim-refund-' + uuid.uuid4().hex})
                refunded += refund.status_code < 400
            if order['status'] in ('CANCELLED', 'FAILED') or (order.get('saga') or {}).get('failure_code'):
                # Operator replenishes sold-out lines; the low-stock alert should then resolve.
                for line in body['items']:
                    a = admin.call('POST', '/api/inventory/adjustments', headers={'Idempotency-Key': str(uuid.uuid4())},
                                   json={'product_id': line['product_id'], 'warehouse_id': warehouse,
                                         'delta': args.restock, 'reason': 'Simulated replenishment after sell-out'})
                    restocked['ok' if a.status_code < 400 else 'failed'] += 1
        print(f'\rOrders: {n}/{args.orders}  {dict(outcomes)}', end='', flush=True)
    print()
    print(f'Run {run}: {dict(outcomes)}; refunds {refunded}; restock adjustments {dict(restocked)}; '
          f'{round(time.monotonic() - started)} s')


if __name__ == '__main__':
    main()
