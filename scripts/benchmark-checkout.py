"""Sold-out rush through the real gateway (step 4): A checkouts race for U units of one product.

Uses the development accounts of the commerce setup (.env DEV_CUSTOMER_* / DEV_OTHER_*, DEV_ADMIN_* for the
isolated TEST warehouse). Run it once with the sold-out pre-check of Orders enabled (default) and once with
ORDERS_STOCK_PRECHECK=0 (orders container recreated) to compare. Never more than U orders are paid either way;
the difference is how much work the losers cost.

Usage (repository root, platform running):
    python scripts/benchmark-checkout.py --label precheck
    python scripts/benchmark-checkout.py --label no-precheck
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

BASE = 'http://127.0.0.1:8080'
EVIDENCE = ROOT / 'docs/evidence/etape4-stock'
PRODUCT = 1001


def call(method, path, token=None, body=None, key=None):
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    if key:
        headers['Idempotency-Key'] = key
    return httpx.request(method, BASE + path, json=body, headers=headers, timeout=60, trust_env=False)


def login(config, name):
    response = call('POST', '/api/auth/login', body={'username': config[f'DEV_{name}_EMAIL'], 'password': config[f'DEV_{name}_PASSWORD']})
    response.raise_for_status()
    return response.json()['access_token']


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--label', required=True)
    parser.add_argument('--attempts', type=int, default=500)
    parser.add_argument('--units', type=int, default=10)
    parser.add_argument('--workers', type=int, default=50)
    args = parser.parse_args()
    config = dotenv_values(ROOT / '.env')
    admin, buyers = login(config, 'ADMIN'), [login(config, 'CUSTOMER'), login(config, 'OTHER')]
    created = call('POST', '/api/inventory/warehouses', admin,
                   {'name': f'Rush {args.label} {uuid4()}', 'city': 'Benchmark', 'capacity_units': 100000, 'classification': 'TEST'})
    created.raise_for_status()
    wid = created.json()['warehouse_id']
    call('POST', '/api/inventory/adjustments', admin,
         {'product_id': PRODUCT, 'warehouse_id': wid, 'delta': args.units, 'reason': 'Sold-out rush benchmark'}, key=str(uuid4())).raise_for_status()

    statuses, latencies, orders, lock = Counter(), [], [], threading.Lock()
    gate = threading.Barrier(args.workers)
    queue = iter(range(args.attempts))

    def worker():
        gate.wait()
        while True:
            with lock:
                index = next(queue, None)
            if index is None:
                return
            body = {'items': [{'product_id': PRODUCT, 'quantity': 1}], 'warehouse_id': wid}
            began = time.perf_counter()
            response = call('POST', '/api/orders', buyers[index % 2], body, key=str(uuid4()))
            elapsed = time.perf_counter() - began
            try:
                payload = response.json()
            except ValueError:  # gateway answers (rate limit, timeout) are not JSON
                payload = {'error': {'code': 'NON_JSON_GATEWAY_RESPONSE'}}
            code = payload.get('error', {}).get('code') if response.status_code >= 400 else 'ORDER_CREATED'
            with lock:
                statuses[f'{response.status_code} {code}'] += 1
                latencies.append(elapsed)
                if 'order_id' in payload:
                    orders.append(payload['order_id'])

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for future in [pool.submit(worker) for _ in range(args.workers)]:
            future.result()
    seconds = time.perf_counter() - began
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:  # let every created order reach its final state
        with db.pg() as conn:
            pending = conn.execute('''SELECT count(*) AS n FROM orders.sagas WHERE order_id = ANY(%s) AND step<>'DONE' ''',
                                   (orders,)).fetchone()['n']
        if pending == 0:
            break
        time.sleep(1)
    with db.pg() as conn:
        final = Counter({r['status']: r['n'] for r in conn.execute(
            'SELECT status,count(*) AS n FROM orders.orders WHERE order_id = ANY(%s) GROUP BY status', (orders,))})
        stock = conn.execute('SELECT quantity,reserved_quantity FROM inventory.stock WHERE product_id=%s AND warehouse_id=%s',
                             (PRODUCT, wid)).fetchone()
        payments = conn.execute('SELECT count(*) AS n FROM payments.payments WHERE order_id = ANY(%s)', (orders,)).fetchone()['n']
        outbox = sum(conn.execute(f"SELECT count(*) AS n FROM {schema}.outbox_events WHERE payload->>'order_id' = ANY(%s)",
                                  ([str(o) for o in orders],)).fetchone()['n'] for schema in ('orders', 'inventory', 'payments'))
    ordered = sorted(latencies)
    report = {
        'label': args.label, 'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(),
        'attempts': args.attempts, 'units': args.units, 'workers': args.workers, 'warehouse_id': wid,
        'seconds': round(seconds, 2), 'requests_per_second': round(args.attempts / seconds, 1),
        'latency_ms_p50': round(1000 * statistics.median(ordered), 1),
        'latency_ms_p95': round(1000 * ordered[int(0.95 * (len(ordered) - 1))], 1),
        'responses': dict(statuses), 'orders_created': len(orders), 'final_order_status': dict(final),
        'payments_created': payments, 'outbox_events_written': outbox,
        'final_stock': {'quantity': stock['quantity'], 'reserved_quantity': stock['reserved_quantity']},
    }
    report['pass'] = final.get('PAID', 0) == args.units and stock['quantity'] == 0 and stock['reserved_quantity'] == 0
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f'rush-{args.label}.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=1))
    if not report['pass']:
        raise SystemExit('Sold-out rush FAILED')


if __name__ == '__main__':
    main()
