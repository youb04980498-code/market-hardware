"""Logistics cost at volume (step 5): parcel opening at payment, status changes, tracking reads.

Copies the isolated volume database (market_volume, loaded with its 279 378 historical parcels and
1.97 million tracking events) into a throw-away database (market_volume_logistics) and replays the exact
SQL of stock-service (its repository functions are imported, not rewritten):

  confirm      reserve + confirm of a paid checkout, without and with the parcel opening of step 5, in
               alternated rounds (medians): what logistics adds to the FINALIZE step of the Saga, and what the
               PostgreSQL sessions wait on meanwhile.
  transitions  parcels walked PENDING -> DELIVERED by concurrent clients: state machine, tracking event and
               outbox event written by the database for every change.
  plans        EXPLAIN (ANALYZE, BUFFERS) of the logistics reads at volume (customer tracking, staff list,
               status counts, simulated carrier queue, order notifications).

market_volume and the application database (market_db) are never modified.

Usage (repository root, after `python data/seeds/volume.py load --target bench`):
    python scripts/benchmark-logistics.py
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
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

# The service's own SQL, imported rather than rewritten.
from stock_service.repositories import reservations as reservation_sql
from stock_service.repositories import shipments as shipment_sql
from stock_service.services.shipments import tracking_number

SOURCE, DATABASE = 'market_volume', 'market_volume_logistics'
EVIDENCE = ROOT / 'docs/evidence/etape5-logistique'
WAREHOUSE, PRODUCT_BASE, ORDER_BASE = 900, 600_000, 900_000_000
PATH = ['PICKING', 'PACKED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED']
ORDERS = count(ORDER_BASE)


def copy_database(products: int) -> None:
    with db.pg('postgres', autocommit=True) as admin:
        admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(DATABASE)))
        admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE {}').format(sql.Identifier(DATABASE), sql.Identifier(SOURCE)))
    with db.pg(DATABASE, autocommit=True) as connection, connection.transaction():
        connection.execute("""INSERT INTO inventory.warehouses(warehouse_id,name,city,capacity_units,classification)
            VALUES(%s,'Benchmark logistics','Local',100000000,'TEST')""", (WAREHOUSE,))
        connection.execute('''INSERT INTO inventory.stock(product_id,warehouse_id,quantity)
            SELECT %s+g,%s,10000 FROM generate_series(1,%s) g''', (PRODUCT_BASE, WAREHOUSE, products))
    with db.pg(DATABASE, autocommit=True) as connection:
        connection.execute('VACUUM ANALYZE')  # what autovacuum does on a settled database


def checkout(connection, product: int, with_parcel: bool) -> int:
    """stock-service reserve() then transition(COMMITTED), as two transactions like the Saga does."""
    oid = next(ORDERS)
    with connection.transaction():
        reservation_sql.order_lock(connection, oid)
        row = reservation_sql.create(connection, oid, product, WAREHOUSE, 1)
        reservation_sql.set_expiry(connection, row['reservation_id'], datetime.now(UTC) + timedelta(minutes=15))
    with connection.transaction():
        reservation_sql.order_lock(connection, oid)
        for row in reservation_sql.lock_order(connection, oid):
            reservation_sql.set_status(connection, row['reservation_id'], 'COMMITTED')
        if with_parcel:
            shipment_sql.open_for_order(connection, oid, 'SIM_STANDARD', None)
    return oid


def percentile(values, share):
    ordered = sorted(values)
    return ordered[int(share * (len(ordered) - 1))]


def run_clients(clients: int, per_client: int, work) -> dict:
    latencies = []

    def client(index):
        local = []
        with db.pg(DATABASE, autocommit=True) as connection:
            for n in range(per_client):
                began = time.perf_counter()
                work(connection, index, n)
                local.append(time.perf_counter() - began)
        return local

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=clients) as pool:
        for result in pool.map(client, range(clients)):
            latencies.extend(result)
    seconds = time.perf_counter() - began
    return {'clients': clients, 'operations': len(latencies), 'seconds': round(seconds, 2),
            'per_second': round(len(latencies) / seconds, 1),
            'latency_ms_p50': round(1000 * statistics.median(latencies), 2),
            'latency_ms_p95': round(1000 * percentile(latencies, 0.95), 2)}


def waits_while(action):
    """Samples what the benchmark's PostgreSQL sessions wait on while `action` runs (CPU = not waiting)."""
    seen, stop = Counter(), threading.Event()

    def sample():
        with db.pg('postgres', autocommit=True) as connection:
            while not stop.is_set():
                for row in connection.execute("""SELECT coalesce(wait_event_type||':'||wait_event,'CPU') AS w, count(*) AS n
                        FROM pg_stat_activity WHERE datname=%s AND state='active' AND pid<>pg_backend_pid() GROUP BY 1""",
                        (DATABASE,)):
                    seen[row['w']] += row['n']
                time.sleep(0.05)

    sampler = threading.Thread(target=sample)
    sampler.start()
    try:
        result = action()
    finally:
        stop.set()
        sampler.join()
    total = sum(seen.values()) or 1
    result['waits_share'] = {k: round(v / total, 3) for k, v in seen.most_common(5)}
    return result


def confirm(clients: int, per_client: int, rounds: int) -> dict:
    """Variants alternate (A B A B ...) so that machine noise hits both; medians are compared."""
    runs = {'without_parcel': [], 'with_parcel': []}
    for _ in range(rounds):
        for label, with_parcel in [('without_parcel', False), ('with_parcel', True)]:
            runs[label].append(waits_while(lambda p=with_parcel: run_clients(clients, per_client, lambda conn, i, n: checkout(
                conn, PRODUCT_BASE + 1 + (i * per_client + n) % 5000, p))))
    result = {'rounds': rounds}
    for label, values in runs.items():
        result[label] = {k: statistics.median(v[k] for v in values)
                         for k in ('per_second', 'latency_ms_p50', 'latency_ms_p95')}
        result[label]['runs'] = values
    return result


def transitions(clients: int, per_client: int) -> dict:
    with db.pg(DATABASE, autocommit=True) as connection:
        parcels = [shipment_sql.open_for_order(connection, checkout(connection, PRODUCT_BASE + 1 + n % 5000, False),
                                               'SIM_STANDARD', None)[0]['shipment_id'] for n in range(clients * per_client)]

    def walk(connection, index, n):
        sid = parcels[index * per_client + n]
        for status in PATH:  # one transaction per status change, as the service does
            with connection.transaction():
                parcel = shipment_sql.lock(connection, sid)
                shipment_sql.track(connection, 'Benchmark', '')
                if status == 'PACKED':
                    shipment_sql.pick(connection, sid)
                shipment_sql.move(connection, sid, status, None, tracking_number(parcel) if status == 'SHIPPED' else None)

    result = run_clients(clients, per_client, walk)
    result['status_changes'] = result['operations'] * len(PATH)
    result['status_changes_per_second'] = round(result['status_changes'] / result['seconds'], 1)
    result['latency_ms_p50_per_change'] = round(result['latency_ms_p50'] / len(PATH), 2)
    with db.pg(DATABASE) as connection:
        written = connection.execute('''SELECT (SELECT count(*) FROM inventory.shipment_events WHERE shipment_id = ANY(%(p)s)) AS events,
            (SELECT count(*) FROM inventory.outbox_events WHERE aggregate_type='shipment' AND aggregate_id = ANY(%(s)s)) AS outbox,
            (SELECT count(*) FROM inventory.shipments WHERE shipment_id = ANY(%(p)s) AND status='DELIVERED') AS delivered''',
            {'p': parcels, 's': [str(p) for p in parcels]}).fetchone()
    result.update(tracking_events_written=written['events'], outbox_events_written=written['outbox'],
                  parcels_delivered=written['delivered'])
    return result


def plans() -> dict:
    with db.pg(DATABASE) as connection:
        parcel = connection.execute("SELECT shipment_id, order_id FROM inventory.shipments WHERE status='DELIVERED' "
                                    'AND shipment_id BETWEEN 60000001 AND 69999999 ORDER BY shipment_id DESC LIMIT 1').fetchone()
        queries = {
            'customer_tracking_events': ('''SELECT status, occurred_at, location, detail FROM inventory.shipment_events
                WHERE shipment_id=%s ORDER BY occurred_at, event_id''', (parcel['shipment_id'],)),
            'parcels_of_an_order': (shipment_sql.SHIPMENT + ' WHERE s.order_id=%s ORDER BY s.shipment_id', (parcel['order_id'],)),
            'staff_list_in_transit': (shipment_sql.SHIPMENT + ''' WHERE s.status='IN_TRANSIT' ORDER BY s.shipment_id DESC LIMIT 50''', ()),
            'open_status_counts': (shipment_sql.OPEN_COUNTS, ()),
            'simulated_carrier_queue': ('''SELECT shipment_id FROM inventory.shipments WHERE next_step_at IS NOT NULL
                AND next_step_at<=now() ORDER BY next_step_at LIMIT 1''', ()),
            'pending_order_notifications': ('''SELECT shipment_id, order_id, order_sync FROM inventory.shipments
                WHERE order_sync IS NOT NULL ORDER BY shipment_id LIMIT 50''', ()),
        }
        result = {}

        def explain(name, query, parameters=()):
            lines = [r['QUERY PLAN'] for r in connection.execute('EXPLAIN (ANALYZE, BUFFERS) ' + query, parameters)]
            result[name] = {'execution_ms': float(lines[-1].split(':')[1].split()[0]), 'plan': lines}

        # Before migration 019 (inside a transaction rolled back): 018 index, counts over every parcel.
        connection.execute('DROP INDEX inventory.shipments_open_idx')
        connection.execute('CREATE INDEX shipments_status_idx ON inventory.shipments(status, created_at)')
        explain('before_019_status_counts_all_parcels', 'SELECT status, count(*) AS n FROM inventory.shipments GROUP BY status')
        explain('before_019_open_status_counts', shipment_sql.OPEN_COUNTS)
        connection.rollback()
        for name, (query, parameters) in queries.items():
            explain(name, query, parameters)
        connection.rollback()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--clients', type=int, default=20)
    parser.add_argument('--checkouts', type=int, default=50, help='checkouts per client and variant')
    parser.add_argument('--parcels', type=int, default=25, help='parcels walked to delivery per client')
    parser.add_argument('--rounds', type=int, default=3, help='alternated rounds of the confirm comparison')
    parser.add_argument('--label', default='benchmark', help='report file name in docs/evidence/etape5-logistique')
    args = parser.parse_args()
    began = time.perf_counter()
    copy_database(5000)
    print(f'copied {SOURCE} in {time.perf_counter() - began:.0f} s', flush=True)
    with db.pg(DATABASE) as connection:
        volume = connection.execute('''SELECT (SELECT count(*) FROM inventory.shipments) AS parcels,
            (SELECT count(*) FROM inventory.shipment_events) AS tracking_events''').fetchone()
    report = {'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(), 'database': DATABASE,
              'volume': volume, 'confirm': confirm(args.clients, args.checkouts, args.rounds)}
    print(json.dumps({k: {m: v[m] for m in ('per_second', 'latency_ms_p50', 'latency_ms_p95')} for k, v in report['confirm'].items()
                      if k != 'rounds'}, indent=1), flush=True)
    report['transitions'] = transitions(args.clients, args.parcels)
    print(json.dumps(report['transitions'], indent=1), flush=True)
    report['plans'] = plans()
    print(json.dumps({k: v['execution_ms'] for k, v in report['plans'].items()}, indent=1))
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f'{args.label}.json').write_text(json.dumps(report, indent=1, default=str) + '\n', encoding='utf-8')
    with db.pg('postgres', autocommit=True) as admin:
        admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(DATABASE)))


if __name__ == '__main__':
    main()
