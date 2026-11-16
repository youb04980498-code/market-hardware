"""Black Friday load test through the real gateway (step 6), driven by the generated scenario.

Open model: requests are sent at the scenario's rate whatever the response times (a closed loop of N users
would slow down with the platform and hide the saturation). Arrivals follow a seeded Poisson process.

Traffic mix (scenario assumptions): 80 % catalogue browsing (GraphQL list, product page, compatible parts,
stock), 15 % cart validation, 5 % checkouts. Real accounts and tokens (.env DEV_CUSTOMER_* / DEV_OTHER_*);
checkouts buy in an isolated TEST warehouse created for the run (DEV_ADMIN_*), never in a real one.

Levels come from data/volume/generated/scenarios/black-friday.json: nominal 27 req/s, burst 49 req/s,
stress 245 req/s (5 x burst). The gateway limits each client IP to 100 req/s (burst 200): from one machine,
the stress level also measures that limit (429 answers are reported apart).

Usage (repository root, platform running):
    python scripts/load-test.py --level nominal --label before
    python scripts/load-test.py --level burst --label before --duration 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import platform
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8080'
SCENARIO = ROOT / 'data/volume/generated/scenarios/black-friday.json'
EVIDENCE = ROOT / 'docs/evidence/etape6-charge'
FIELDS = 'productId sku name brand category priceCents currency active attributes publicationVersion'
CHECKOUT_PRODUCT = 1001
# Share of each request kind (browse 80 %, cart 15 %, checkout 5 %, as in the scenario assumptions).
MIX = [('catalogue_list', 0.30), ('product_page', 0.28), ('compatible_parts', 0.12), ('stock', 0.10),
       ('cart_validate', 0.15), ('checkout', 0.05)]


def levels(scenario):
    found = {level['level']: level['requests_per_second'] for level in scenario['load_test_levels']}
    found.setdefault('stress', round(5 * found['burst'], 1))
    return found


def login(config, name):
    response = httpx.post(BASE + '/api/auth/login', json={'username': config[f'DEV_{name}_EMAIL'],
                          'password': config[f'DEV_{name}_PASSWORD']}, timeout=30, trust_env=False)
    response.raise_for_status()
    return response.json()['access_token']


def prepare(config, args):
    admin = login(config, 'ADMIN')
    tokens = [login(config, 'CUSTOMER'), login(config, 'OTHER')]
    headers = {'Authorization': 'Bearer ' + admin}
    created = httpx.post(BASE + '/api/inventory/warehouses', headers=headers, timeout=30, trust_env=False,
                         json={'name': f'Load test {args.label} {uuid4()}', 'city': 'Benchmark',
                               'capacity_units': 1_000_000, 'classification': 'TEST'})
    created.raise_for_status()
    wid = created.json()['warehouse_id']
    httpx.post(BASE + '/api/inventory/adjustments', headers={**headers, 'Idempotency-Key': str(uuid4())}, timeout=30,
               trust_env=False, json={'product_id': CHECKOUT_PRODUCT, 'warehouse_id': wid, 'delta': 100_000,
                                      'reason': 'Load test stock'}).raise_for_status()
    page = httpx.post(BASE + '/graphql', timeout=30, trust_env=False, json={
        'query': '{products(page:1,pageSize:100){items{productId}}}'}).json()
    products = [int(p['productId']) for p in page['data']['products']['items']]
    return tokens, wid, products


def request_for(kind, rng, tokens, wid, products):
    """(method, path, body, token, key) of one request of this kind."""
    token = rng.choice(tokens)
    product = rng.choice(products)
    if kind == 'catalogue_list':
        query = f'query($page:Int!){{products(page:$page,pageSize:24){{items{{{FIELDS}}} total hasNext}}}}'
        return 'POST', '/graphql', {'query': query, 'variables': {'page': rng.randint(1, 20)}}, None, None
    if kind == 'product_page':
        return 'POST', '/graphql', {'query': f'query($id:ID!){{product(productId:$id){{{FIELDS}}}}}',
                                    'variables': {'id': str(product)}}, None, None
    if kind == 'compatible_parts':
        return 'POST', '/graphql', {'query': 'query($id:ID!){compatibleProducts(productId:$id){product{productId name priceCents} rule}}',
                                    'variables': {'id': str(product)}}, None, None
    if kind == 'stock':
        return 'GET', f'/api/inventory/products/{product}', None, token, None
    cart = {'items': [{'product_id': CHECKOUT_PRODUCT, 'quantity': 1}], 'warehouse_id': wid}
    if kind == 'cart_validate':
        return 'POST', '/api/orders/cart/validate', cart, token, None
    return 'POST', '/api/orders', cart, token, str(uuid4())


async def run(rate, duration, seed, tokens, wid, products, timeout):
    rng = random.Random(seed)
    kinds, weights = zip(*MIX)
    results = []
    limits = httpx.Limits(max_connections=2000, max_keepalive_connections=500)
    async with httpx.AsyncClient(base_url=BASE, timeout=timeout, limits=limits, trust_env=False) as client:
        async def one(kind, method, path, body, token, key):
            headers = {}
            if token:
                headers['Authorization'] = 'Bearer ' + token
            if key:
                headers['Idempotency-Key'] = key
            began = time.perf_counter()
            try:
                response = await client.request(method, path, json=body, headers=headers)
                status = response.status_code
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                code = (payload.get('error') or {}).get('code') if status >= 400 else None
                if status == 200 and path == '/graphql' and payload.get('errors'):
                    status, code = 502, 'GRAPHQL_ERROR'
                if status >= 400 and not code:
                    code = 'GATEWAY_' + str(status)
            except httpx.TimeoutException:
                status, code = 0, 'CLIENT_TIMEOUT'
            except httpx.HTTPError as exc:
                status, code = 0, type(exc).__name__
            results.append((kind, status, code, time.perf_counter() - began))

        tasks, began, at = [], time.perf_counter(), 0.0
        while at < duration:
            kind = rng.choices(kinds, weights)[0]
            spec = request_for(kind, rng, tokens, wid, products)
            delay = began + at - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            tasks.append(asyncio.create_task(one(kind, *spec)))
            at += rng.expovariate(rate)
        sent_seconds = time.perf_counter() - began
        await asyncio.gather(*tasks)
        total_seconds = time.perf_counter() - began
    return results, sent_seconds, total_seconds


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else None


def summarise(results, rate, duration, sent_seconds, total_seconds):
    def stats(rows):
        ok = [r[3] for r in rows if 200 <= r[1] < 300]
        all_latencies = [r[3] for r in rows]
        return {'requests': len(rows), 'succeeded': len(ok),
                'success_rate': round(len(ok) / len(rows), 4) if rows else None,
                'latency_ms_p50': round(1000 * statistics.median(all_latencies), 1) if rows else None,
                'latency_ms_p95': round(1000 * percentile(all_latencies, 0.95), 1) if rows else None,
                'latency_ms_p99': round(1000 * percentile(all_latencies, 0.99), 1) if rows else None,
                'errors': dict(Counter(f'{r[1]} {r[2]}' for r in rows if not 200 <= r[1] < 300).most_common())}
    by_kind = defaultdict(list)
    for row in results:
        by_kind[row[0]].append(row)
    overall = stats(results)
    overall['target_rps'] = rate
    overall['sent_rps'] = round(len(results) / sent_seconds, 1)
    overall['completed_rps'] = round(overall['succeeded'] / total_seconds, 1)
    overall['rate_limited_429'] = sum(1 for r in results if r[1] == 429)
    return {'overall': overall, 'by_kind': {k: stats(v) for k, v in sorted(by_kind.items())},
            'duration_seconds': duration, 'drain_seconds': round(total_seconds - sent_seconds, 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--level', default='nominal', help='nominal | burst | stress | a number of requests per second')
    parser.add_argument('--duration', type=float, default=60)
    parser.add_argument('--label', required=True)
    parser.add_argument('--seed', type=int, default=20261127)
    parser.add_argument('--timeout', type=float, default=15)
    args = parser.parse_args()
    if not SCENARIO.exists():
        raise SystemExit('No scenario. Run: python data/volume/generate.py')
    scenario = json.loads(SCENARIO.read_text(encoding='utf-8'))
    rate = float(levels(scenario).get(args.level, None) or args.level)
    config = dotenv_values(ROOT / '.env')
    tokens, wid, products = prepare(config, args)
    started = datetime.now(UTC).isoformat()
    results, sent_seconds, total_seconds = asyncio.run(
        run(rate, args.duration, args.seed, tokens, wid, products, args.timeout))
    report = {'label': args.label, 'level': args.level, 'started_at': started, 'host': platform.platform(),
              'scenario': scenario['scenario'], 'warehouse_id': wid, 'mix': dict(MIX),
              **summarise(results, rate, args.duration, sent_seconds, total_seconds)}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / f'load-{args.label}-{args.level}.json'
    path.write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    overall = report['overall']
    print(f"{args.label} {args.level}: target {rate} req/s, sent {overall['sent_rps']}, ok {overall['completed_rps']}/s, "
          f"success {overall['success_rate']:.1%}, p50 {overall['latency_ms_p50']} ms, p95 {overall['latency_ms_p95']} ms, "
          f"p99 {overall['latency_ms_p99']} ms, 429 {overall['rate_limited_429']}")
    for kind, values in report['by_kind'].items():
        print(f"  {kind:<17} n={values['requests']:<5} ok={values['success_rate']:.1%} p50={values['latency_ms_p50']} "
              f"p95={values['latency_ms_p95']} errors={values['errors']}")
    sys.stdout.flush()


if __name__ == '__main__':
    main()
