"""Partitioning, measured before deciding (step 9): plain table vs monthly/daily partitions, same data.

Runs on the isolated volume database market_volume, in a scratch schema partition_lab that is dropped at the
end (the tracked tables are only read). For each candidate:
  orders            200 000 orders: one month's revenue, lookup by order id, revenue per month over a year;
  shipment_events   2 million tracking events: one parcel's tracking, one month's count, removing a month
                    (DELETE vs DROP of the partition);
  application_logs  synthetic 30 days x 60 000 technical logs: 7-day retention purge (DELETE vs DROP of daily
                    partitions), with the WAL written.
Each query: best of 5 EXPLAIN ANALYZE runs after a warm-up.

Usage (repository root, after `python data/seeds/volume.py load --target bench`):
    python scripts/benchmark-partitioning.py
"""
from __future__ import annotations

import json
import platform
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

EVIDENCE = ROOT / 'docs/evidence/etape9-partitionnement-retours'
LAB = 'partition_lab'


def months(first: date, last: date):
    current = first
    while current <= last:
        following = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
        yield current, following
        current = following


def best(conn, query, params=(), runs=5):
    timings, plan = [], None
    for _ in range(runs + 1):
        lines = [r['QUERY PLAN'] for r in conn.execute('EXPLAIN (ANALYZE, BUFFERS) ' + query, params)]
        timings.append(float(lines[-1].split(':')[1].split()[0]))
        plan = lines
    return {'execution_ms': min(timings[1:]), 'plan_head': [line.strip() for line in plan[:6]]}


def timed(conn, statement, params=()):
    lsn = conn.execute('SELECT pg_current_wal_insert_lsn() AS l').fetchone()['l']
    began = time.perf_counter()
    conn.execute(statement, params)
    seconds = time.perf_counter() - began
    wal = conn.execute('SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(), %s) AS b', (lsn,)).fetchone()['b']
    return {'seconds': round(seconds, 3), 'wal_mb': round(float(wal) / 1e6, 1)}


def setup_orders(conn):
    conn.execute(f'CREATE TABLE {LAB}.orders_plain (LIKE orders.orders INCLUDING DEFAULTS)')
    conn.execute(f'INSERT INTO {LAB}.orders_plain SELECT * FROM orders.orders')
    conn.execute(f'ALTER TABLE {LAB}.orders_plain ADD PRIMARY KEY (order_id)')
    conn.execute(f'CREATE INDEX ON {LAB}.orders_plain (created_at)')
    conn.execute(f'CREATE TABLE {LAB}.orders_part (LIKE orders.orders INCLUDING DEFAULTS) PARTITION BY RANGE (created_at)')
    for start, end in months(date(2020, 1, 1), date(2027, 12, 1)):
        conn.execute(f"CREATE TABLE {LAB}.orders_p{start:%Y%m} PARTITION OF {LAB}.orders_part "
                     f"FOR VALUES FROM ('{start}') TO ('{end}')")
    conn.execute(f'INSERT INTO {LAB}.orders_part SELECT * FROM orders.orders')
    # A partitioned table's primary key must contain the partition key.
    conn.execute(f'ALTER TABLE {LAB}.orders_part ADD PRIMARY KEY (order_id, created_at)')
    conn.execute(f'CREATE INDEX ON {LAB}.orders_part (created_at)')


def measure_orders(conn):
    oid = conn.execute('SELECT order_id FROM orders.orders WHERE order_id > 10100000 ORDER BY order_id LIMIT 1').fetchone()['order_id']
    month = "created_at >= '2025-11-01' AND created_at < '2025-12-01' AND status IN ('PAID','SHIPPED','DELIVERED')"
    yearly = ("SELECT date_trunc('month', created_at) m, sum(total_cents) FROM {t} WHERE created_at >= '2025-11-01' "
              "AND created_at < '2026-11-01' GROUP BY 1")
    out = {}
    for name in ('plain', 'part'):
        table = f'{LAB}.orders_{name}'
        out[name] = {
            'one_month_revenue': best(conn, f'SELECT sum(total_cents) FROM {table} WHERE {month}'),
            'lookup_by_order_id': best(conn, f'SELECT * FROM {table} WHERE order_id = %s', (oid,)),
            'revenue_per_month_one_year': best(conn, yearly.format(t=table)),
        }
    return out


def setup_events(conn):
    conn.execute(f'CREATE TABLE {LAB}.events_plain (LIKE inventory.shipment_events INCLUDING DEFAULTS)')
    conn.execute(f'INSERT INTO {LAB}.events_plain SELECT * FROM inventory.shipment_events')
    conn.execute(f'ALTER TABLE {LAB}.events_plain ADD PRIMARY KEY (event_id)')
    conn.execute(f'CREATE INDEX ON {LAB}.events_plain (shipment_id, occurred_at)')
    conn.execute(f'CREATE INDEX ON {LAB}.events_plain (occurred_at)')
    conn.execute(f'CREATE TABLE {LAB}.events_part (LIKE inventory.shipment_events INCLUDING DEFAULTS) '
                 'PARTITION BY RANGE (occurred_at)')
    for start, end in months(date(2025, 10, 1), date(2027, 12, 1)):
        conn.execute(f"CREATE TABLE {LAB}.events_p{start:%Y%m} PARTITION OF {LAB}.events_part "
                     f"FOR VALUES FROM ('{start}') TO ('{end}')")
    conn.execute(f'INSERT INTO {LAB}.events_part SELECT * FROM inventory.shipment_events')
    conn.execute(f'ALTER TABLE {LAB}.events_part ADD PRIMARY KEY (event_id, occurred_at)')
    conn.execute(f'CREATE INDEX ON {LAB}.events_part (shipment_id, occurred_at)')


def measure_events(conn):
    parcel = conn.execute("SELECT shipment_id, created_at FROM inventory.shipments WHERE status='DELIVERED' "
                          'ORDER BY shipment_id DESC LIMIT 1').fetchone()
    sid = parcel['shipment_id']
    month = "occurred_at >= '2025-11-01' AND occurred_at < '2025-12-01'"
    out = {}
    for name in ('plain', 'part'):
        table = f'{LAB}.events_{name}'
        out[name] = {
            'tracking_of_one_parcel': best(conn, f'SELECT * FROM {table} WHERE shipment_id = %s ORDER BY occurred_at', (sid,)),
            # The parcel's creation date bounds its events: earlier monthly partitions are pruned.
            'tracking_bounded_by_parcel_date': best(conn, f'SELECT * FROM {table} WHERE shipment_id = %s '
                                                    'AND occurred_at >= %s ORDER BY occurred_at', (sid, parcel['created_at'])),
            'events_of_one_month': best(conn, f'SELECT count(*) FROM {table} WHERE {month}'),
        }
    out['plain']['remove_one_month'] = timed(conn, f'DELETE FROM {LAB}.events_plain WHERE {month}')
    out['part']['remove_one_month'] = timed(conn, f'DROP TABLE {LAB}.events_p202511')
    return out


def setup_logs(conn, days=30, per_day=60_000):
    columns = 'log_id bigint, service_name text, level text, path text, status_code int, duration_ms numeric, message text, created_at timestamptz'
    conn.execute(f'CREATE TABLE {LAB}.logs_plain ({columns})')
    conn.execute(f'CREATE TABLE {LAB}.logs_part ({columns}) PARTITION BY RANGE (created_at)')
    for day in range(days + 1):
        conn.execute(f"CREATE TABLE {LAB}.logs_d{day:02d} PARTITION OF {LAB}.logs_part FOR VALUES FROM "
                     f"(date_trunc('day', now()) - interval '{day} days') TO "
                     f"(date_trunc('day', now()) - interval '{day} days' + interval '1 day')")
    fill = (f"SELECT g, 'orders', 'INFO', '/api/orders', 200, 12.5, 'HTTP request completed', "
            f"date_trunc('day', now()) - (g / {per_day}) * interval '1 day' + (g % {per_day}) * interval '1 second' "
            f'FROM generate_series(0, {days * per_day - 1}) g')
    conn.execute(f'INSERT INTO {LAB}.logs_plain {fill}')
    conn.execute(f'INSERT INTO {LAB}.logs_part {fill}')
    for table in ('logs_plain', 'logs_part'):
        conn.execute(f'CREATE INDEX ON {LAB}.{table} (created_at)')


def measure_logs(conn, days=30):
    delete = timed(conn, f"DELETE FROM {LAB}.logs_plain WHERE created_at < date_trunc('day', now()) - interval '7 days'")
    drops = ', '.join(f'{LAB}.logs_d{day:02d}' for day in range(8, days + 1))
    drop = timed(conn, f'DROP TABLE {drops}')
    return {'rows_per_day': 60_000, 'days_kept': 7, 'plain_delete': delete, 'partitioned_drop': drop}


def main():
    report = {'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(), 'database': 'market_volume'}
    with db.pg('market_volume', autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS {LAB} CASCADE')
        conn.execute(f'CREATE SCHEMA {LAB}')
        try:
            began = time.perf_counter()
            setup_orders(conn)
            setup_events(conn)
            setup_logs(conn)
            conn.execute('VACUUM ANALYZE')
            print(f'lab ready in {time.perf_counter() - began:.0f} s', flush=True)
            report['orders'] = measure_orders(conn)
            report['shipment_events'] = measure_events(conn)
            report['application_logs'] = measure_logs(conn)
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS {LAB} CASCADE')
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'partitioning.json').write_text(json.dumps(report, indent=1, default=str) + '\n', encoding='utf-8')
    for table in ('orders', 'shipment_events'):
        for query in report[table]['plain']:
            p, q = report[table]['plain'][query], report[table]['part'][query]
            key = 'execution_ms' if 'execution_ms' in p else 'seconds'
            print(f'{table:<16} {query:<28} plain {p[key]:>10} part {q[key]:>10} ({key})')
    print('application_logs', json.dumps(report['application_logs']))


if __name__ == '__main__':
    main()
