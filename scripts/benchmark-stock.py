"""Stock under heavy demand (step 4): service reservation path with and without the warehouse lock.

Builds a throw-away database (market_volume_stock) from the tracked migrations and replays the exact SQL of
stock-service for a checkout: reserve (order advisory lock, [warehouse row lock], create_reservation,
expiry), then confirm (order lock, [warehouse row lock], reservation row locks, COMMITTED).

  throughput  N clients, each buying its own product in the SAME warehouse: with the warehouse lock every
              checkout of the warehouse waits for the previous one; without it only same-product buyers wait.
  last units  B buyers race for one product holding U units: exactly U reservations, stock never negative.

The application database (market_db) is never touched.

Usage (repository root, platform running):
    python scripts/benchmark-stock.py --label before --warehouse-lock
    python scripts/benchmark-stock.py --label after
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

DATABASE = 'market_volume_stock'
EVIDENCE = ROOT / 'docs/evidence/etape4-stock'
WAREHOUSE, PRODUCT_BASE, HOT_PRODUCT, ORDER_BASE = 900, 600_000, 699_999, 800_000_000


def create_database(products: int, hot_units: int) -> None:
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
        with connection.transaction():
            connection.execute("""INSERT INTO inventory.warehouses(warehouse_id,name,city,capacity_units,classification)
                VALUES(%s,'Benchmark','Local',100000000,'TEST')""", (WAREHOUSE,))
            connection.execute('''INSERT INTO inventory.stock(product_id,warehouse_id,quantity)
                SELECT %s+g,%s,100000 FROM generate_series(1,%s) g''', (PRODUCT_BASE, WAREHOUSE, products))
            connection.execute('INSERT INTO inventory.stock(product_id,warehouse_id,quantity) VALUES(%s,%s,%s)',
                               (HOT_PRODUCT, WAREHOUSE, hot_units))


class Checkout:
    """The two stock-service transactions of a checkout, optionally with the warehouse row lock."""

    def __init__(self, connection, warehouse_lock: bool):
        self.connection, self.warehouse_lock = connection, warehouse_lock

    def reserve(self, order_id, product_id):
        with self.connection.transaction():
            self.connection.execute('SELECT pg_advisory_xact_lock(%s)', (order_id,))
            if self.warehouse_lock:
                self.connection.execute('SELECT warehouse_id FROM inventory.warehouses WHERE warehouse_id=%s FOR UPDATE', (WAREHOUSE,))
            row = self.connection.execute('SELECT * FROM inventory.create_reservation(%s,%s,%s,1)',
                                          (order_id, product_id, WAREHOUSE)).fetchone()
            self.connection.execute("UPDATE inventory.reservations SET expires_at=now()+interval '15 minutes' WHERE reservation_id=%s",
                                    (row['reservation_id'],))

    def confirm(self, order_id):
        with self.connection.transaction():
            self.connection.execute('SELECT pg_advisory_xact_lock(%s)', (order_id,))
            if self.warehouse_lock:
                self.connection.execute('SELECT warehouse_id FROM inventory.warehouses WHERE warehouse_id=%s FOR UPDATE', (WAREHOUSE,))
            rows = self.connection.execute('SELECT reservation_id FROM inventory.reservations WHERE order_id=%s ORDER BY reservation_id FOR UPDATE',
                                           (order_id,)).fetchall()
            for row in rows:
                self.connection.execute("UPDATE inventory.reservations SET status='COMMITTED' WHERE reservation_id=%s", (row['reservation_id'],))


def throughput(clients: int, seconds: float, warehouse_lock: bool, offset: int) -> dict:
    latencies, errors, waiters, stop = [], [], [], threading.Event()
    counter, lock = iter(range(ORDER_BASE + offset, ORDER_BASE + offset + 10**7)), threading.Lock()

    def client(product_id):
        with db.pg(DATABASE, autocommit=True) as connection:
            checkout = Checkout(connection, warehouse_lock)
            while not stop.is_set():
                with lock:
                    order_id = next(counter)
                began = time.perf_counter()
                try:
                    checkout.reserve(order_id, product_id)
                    checkout.confirm(order_id)
                except psycopg.Error as exc:
                    errors.append(type(exc).__name__)
                    continue
                latencies.append(time.perf_counter() - began)

    def sampler():
        with db.pg(DATABASE, autocommit=True) as connection:
            while not stop.is_set():
                waiters.append(connection.execute('''SELECT count(*) AS n FROM pg_stat_activity WHERE datname=current_database()
                    AND wait_event_type='Lock' ''').fetchone()['n'])
                time.sleep(0.05)

    threads = [threading.Thread(target=client, args=(PRODUCT_BASE + i + 1,)) for i in range(clients)]
    threads.append(threading.Thread(target=sampler))
    for thread in threads:
        thread.start()
    began = time.perf_counter()
    time.sleep(seconds)
    stop.set()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - began
    ordered = sorted(latencies) or [0.0]
    return {'clients': clients, 'checkouts': len(latencies), 'checkouts_per_second': round(len(latencies) / elapsed, 1),
            'latency_ms_p50': round(1000 * statistics.median(ordered), 1),
            'latency_ms_p95': round(1000 * ordered[int(0.95 * (len(ordered) - 1))], 1),
            'lock_waiters_avg': round(statistics.mean(waiters or [0]), 2), 'lock_waiters_max': max(waiters or [0]),
            'errors': len(errors)}


def last_units(buyers: int, units: int, workers: int, warehouse_lock: bool) -> dict:
    gate = threading.Barrier(workers)
    queue, lock = iter(range(buyers)), threading.Lock()
    outcomes = {'reserved': 0, 'refused_insufficient_stock': 0, 'other': 0}

    def worker():
        with db.pg(DATABASE, autocommit=True) as connection:
            checkout = Checkout(connection, warehouse_lock)
            gate.wait()
            while True:
                with lock:
                    index = next(queue, None)
                if index is None:
                    return
                order_id = ORDER_BASE + 9_000_000 + index
                try:
                    checkout.reserve(order_id, HOT_PRODUCT)
                    checkout.confirm(order_id)
                    result = 'reserved'
                except psycopg.errors.CheckViolation as exc:
                    result = 'refused_insufficient_stock' if 'Insufficient available stock' in str(exc) else 'other'
                except psycopg.Error:
                    result = 'other'
                with lock:
                    outcomes[result] += 1

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(worker) for _ in range(workers)]:
            future.result()
    seconds = time.perf_counter() - began
    with db.pg(DATABASE) as connection:
        stock = connection.execute('SELECT quantity,reserved_quantity FROM inventory.stock WHERE product_id=%s AND warehouse_id=%s',
                                   (HOT_PRODUCT, WAREHOUSE)).fetchone()
        committed = connection.execute("SELECT count(*) AS n FROM inventory.reservations WHERE product_id=%s AND status='COMMITTED'",
                                       (HOT_PRODUCT,)).fetchone()['n']
    return {'buyers': buyers, 'units': units, 'workers': workers, 'seconds': round(seconds, 2), **outcomes,
            'committed_reservations': committed, 'final_quantity': stock['quantity'],
            'final_reserved_quantity': stock['reserved_quantity'],
            'pass': outcomes['reserved'] == committed == units and stock['quantity'] == 0 and stock['reserved_quantity'] == 0
                    and outcomes['other'] == 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--label', required=True)
    parser.add_argument('--warehouse-lock', action='store_true', help='replay the pre-step-4 service path')
    parser.add_argument('--clients', type=lambda s: [int(x) for x in s.split(',')], default=[1, 10, 50])
    parser.add_argument('--seconds', type=float, default=15.0)
    parser.add_argument('--buyers', type=int, default=500)
    parser.add_argument('--units', type=int, default=10)
    parser.add_argument('--workers', type=int, default=50)
    args = parser.parse_args()
    create_database(max(args.clients), args.units)
    report = {'label': args.label, 'warehouse_lock': args.warehouse_lock, 'started_at': datetime.now(UTC).isoformat(),
              'host': platform.platform(), 'throughput': [], 'last_units': None}
    print(f'Stock benchmark {args.label} (warehouse lock: {args.warehouse_lock})', flush=True)
    for index, clients in enumerate(args.clients):
        result = throughput(clients, args.seconds, args.warehouse_lock, index * 10**7)
        report['throughput'].append(result)
        print(f'  {clients:>3} clients, distinct products, same warehouse: {result}', flush=True)
    report['last_units'] = last_units(args.buyers, args.units, args.workers, args.warehouse_lock)
    print(f"  {args.buyers} buyers for {args.units} units: {report['last_units']}", flush=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f'{args.label}.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    with db.pg('postgres', autocommit=True) as admin:
        admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(DATABASE)))
    if not report['last_units']['pass']:
        raise SystemExit('Last-unit race FAILED')


if __name__ == '__main__':
    main()
