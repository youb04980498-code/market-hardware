"""Concurrency proof for promotion codes (step 3): N concurrent checkouts race for a code limited to L uses.

Builds a throw-away database (market_volume_promo) from the tracked migrations, creates A customers and one
code limited to L uses, then A concurrent checkouts (order + line + redemption, one transaction each, as the
Orders service writes them) try to use it. Expected: exactly L accepted, A - L refused, used_count = L,
never more. A second run without any code gives the baseline cost of the same checkout.

The application database (market_db) is never touched.

Usage (repository root, platform running):
    python scripts/benchmark-promo.py                # 5 000 attempts, limit 1 000, 50 connections
    python scripts/benchmark-promo.py --attempts 500 --limit 100 --workers 20
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

DATABASE = 'market_volume_promo'
EVIDENCE = ROOT / 'docs/evidence/etape3-promo'
CUSTOMER_BASE, ORDER_BASE, CODE_ID = 70_000_000, 80_000_000, 1


def create_database() -> None:
    with db.pg('postgres', autocommit=True) as admin:
        admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(DATABASE)))
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(DATABASE)))
    with db.pg(DATABASE, autocommit=True) as connection:
        connection.execute('CREATE SCHEMA IF NOT EXISTS monitoring')
        connection.execute('''CREATE TABLE IF NOT EXISTS monitoring.schema_migrations
            (version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())''')
        for path in sorted((ROOT / 'data/migrations/postgres').glob('*.sql')):
            content = path.read_text(encoding='utf-8')
            with connection.transaction():
                connection.execute(content)
                connection.execute('INSERT INTO monitoring.schema_migrations(version,checksum) VALUES(%s,%s)',
                                   (path.name, hashlib.sha256(content.encode()).hexdigest()))


def prepare(attempts: int, limit: int) -> None:
    with db.pg(DATABASE) as connection:
        connection.execute('''INSERT INTO orders.customers(customer_id,first_name,last_name,email)
            SELECT %s+g,'Bench','Buyer','bench-'||g||'@promo.test' FROM generate_series(1,%s) g''', (CUSTOMER_BASE, attempts))
        connection.execute('''INSERT INTO orders.promo_codes(code_id,code,kind,value,starts_at,ends_at,max_uses,once_per_customer)
            VALUES(%s,'BENCH1000','AMOUNT',1000,now()-interval '1 day',now()+interval '1 day',%s,true)''', (CODE_ID, limit))
        connection.commit()


def run(attempts: int, workers: int, with_code: bool, offset: int) -> dict:
    """One checkout per customer, all released at once behind a barrier."""
    latencies, outcomes, lock = [], {'accepted': 0, 'exhausted': 0, 'other': 0}, threading.Lock()
    other_errors: list[str] = []
    gate = threading.Barrier(workers)
    queue = iter(range(1, attempts + 1))

    def worker():
        with db.pg(DATABASE, autocommit=True) as connection:
            # Same rows and triggers as an Orders service checkout (outbox events stay unpublished here).
            gate.wait()
            while True:
                with lock:
                    index = next(queue, None)
                if index is None:
                    return
                customer, order = CUSTOMER_BASE + index, ORDER_BASE + offset + index
                began = time.perf_counter()
                try:
                    with connection.transaction():
                        connection.execute("""INSERT INTO orders.orders(order_id,customer_id,status,total_cents,discount_cents)
                            VALUES(%s,%s,'PENDING',%s,%s)""", (order, customer, 9000 if with_code else 10000, 1000 if with_code else 0))
                        connection.execute('INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents) VALUES(%s,1,1,10000)',
                                           (order,))
                        if with_code:
                            connection.execute('''INSERT INTO orders.promo_redemptions(code_id,order_id,customer_id,discount_cents)
                                VALUES(%s,%s,%s,1000)''', (CODE_ID, order, customer))
                    result = 'accepted'
                except psycopg.errors.CheckViolation as exc:
                    result = 'exhausted' if 'Promo code unavailable' in str(exc) else 'other'
                    if result == 'other':
                        other_errors.append(str(exc).splitlines()[0])
                except psycopg.Error as exc:
                    result = 'other'
                    other_errors.append(type(exc).__name__ + ': ' + str(exc).splitlines()[0])
                elapsed = time.perf_counter() - began
                with lock:
                    outcomes[result] += 1
                    latencies.append(elapsed)

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(worker) for _ in range(workers)]:
            future.result()
    seconds = time.perf_counter() - began
    ordered = sorted(latencies)
    return {'with_code': with_code, 'attempts': attempts, 'workers': workers, 'seconds': round(seconds, 2),
            'checkouts_per_second': round(attempts / seconds, 1), **outcomes,
            'latency_ms_p50': round(1000 * statistics.median(ordered), 1),
            'latency_ms_p95': round(1000 * ordered[int(0.95 * (len(ordered) - 1))], 1),
            'latency_ms_max': round(1000 * ordered[-1], 1), 'first_other_errors': sorted(set(other_errors))[:3]}


def state() -> dict:
    with db.pg(DATABASE) as connection:
        return connection.execute('''SELECT c.max_uses,c.used_count,
            (SELECT count(*) FROM orders.promo_redemptions WHERE code_id=c.code_id AND status='ACTIVE') AS active_redemptions,
            (SELECT count(DISTINCT customer_id) FROM orders.promo_redemptions WHERE code_id=c.code_id) AS distinct_customers,
            (SELECT count(*) FROM orders.orders WHERE discount_cents>0) AS discounted_orders
            FROM orders.promo_codes c WHERE code_id=%s''', (CODE_ID,)).fetchone()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--attempts', type=int, default=5000)
    parser.add_argument('--limit', type=int, default=1000)
    parser.add_argument('--workers', type=int, default=50)
    parser.add_argument('--keep', action='store_true')
    args = parser.parse_args()
    print(f'Promotion race: {args.attempts} checkouts, limit {args.limit}, {args.workers} connections', flush=True)
    create_database()
    prepare(args.attempts, args.limit)
    baseline = run(args.attempts, args.workers, False, 0)
    print('  without code:', json.dumps(baseline), flush=True)
    race = run(args.attempts, args.workers, True, args.attempts)
    print('  with code   :', json.dumps(race), flush=True)
    final = state()
    print('  final state :', json.dumps(final), flush=True)
    passed = (race['accepted'] == args.limit == final['used_count'] == final['active_redemptions'] == final['discounted_orders']
              and race['exhausted'] == args.attempts - args.limit and race['other'] == 0 and baseline['accepted'] == args.attempts)
    report = {'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(),
              'parameters': vars(args), 'baseline_without_code': baseline, 'race_with_code': race,
              'final_state': final, 'result': 'PASS' if passed else 'FAIL'}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'promo-race.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print('Result:', report['result'], '->', (EVIDENCE / 'promo-race.json').relative_to(ROOT))
    if not args.keep:
        with db.pg('postgres', autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(DATABASE)))
    if not passed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
