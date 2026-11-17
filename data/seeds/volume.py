"""Load the generated volume dataset (data/volume/generated) into the platform.

Targets
  bench  isolated PostgreSQL database `market_volume` (same migrations, no catalogue).
         Safe for performance work: the application, its tests and its data are untouched.
  main   the application: commerce history and stock in market_db, catalogue authored in UnoPim
         and approved, then published to MongoDB/Neo4j by the product-sync worker (ADR 0002).

Every SQL batch runs in its own transaction, so an interrupted load can simply be restarted.
Rows already present are skipped (identifiers are fixed by the generator).

Usage (repository root):
    python data/seeds/volume.py load --target bench
    python data/seeds/volume.py load --target main
    python data/seeds/volume.py verify --target main
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase2 as db  # reuse connection helpers and conventions of the tracked seed importer

ROOT = db.ROOT
GENERATED = ROOT / 'data/volume/generated'
LOCK = 734629206
DATABASES = {'bench': 'market_volume', 'main': 'market_db'}

ORDER_COLUMNS = ['order_id', 'customer_id', 'status', 'total_cents', 'currency', 'created_at', 'updated_at', 'discount_cents']
ITEM_COLUMNS = ['order_item_id', 'order_id', 'product_id', 'quantity', 'unit_price_cents', 'sku', 'product_name',
                'currency', 'publication_version', 'warehouse_id']
PAYMENT_COLUMNS = ['payment_id', 'order_id', 'amount_cents', 'status', 'method', 'idempotency_key', 'currency',
                   'simulation', 'attempts', 'created_at']
INVOICE_COLUMNS = ['invoice_id', 'order_id', 'payment_id', 'invoice_number', 'issued_at', 'total_cents',
                   'pdf_object_key', 'status']
STAGES = {
    'warehouses': ('inventory.warehouses', ['warehouse_id', 'name', 'city', 'capacity_units', 'classification']),
    'stock': ('inventory.stock', ['product_id', 'warehouse_id', 'quantity', 'reserved_quantity']),
    'customers': ('orders.customers', ['customer_id', 'first_name', 'last_name', 'email', 'created_at']),
    'orders': ('orders.orders', ORDER_COLUMNS),
    'order_items': ('orders.order_items', ITEM_COLUMNS),
    'payments': ('payments.payments', PAYMENT_COLUMNS),
    'invoices': ('payments.invoices', INVOICE_COLUMNS),
    'promo_codes': ('orders.promo_codes', ['code_id', 'code', 'description', 'kind', 'value', 'starts_at', 'ends_at',
                                           'min_subtotal_cents', 'max_uses', 'once_per_customer', 'active', 'created_at']),
    # once_per_customer is copied from the code by the redemption trigger; used_count is consumed by it.
    'promo_redemptions': ('orders.promo_redemptions', ['redemption_id', 'code_id', 'order_id', 'customer_id', 'discount_cents',
                                                       'status', 'created_at', 'released_at']),
    # Step 5: historical parcels (inventory schema). Recorded as they were: the import mode bypasses the live
    # rules (new parcels start PENDING, paid quantities) and the tracking trigger; events are copied.
    'shipments': ('inventory.shipments', ['shipment_id', 'order_id', 'warehouse_id', 'carrier_id', 'status', 'tracking_number',
                                          'promised_at', 'created_at', 'updated_at', 'packed_at', 'shipped_at', 'delivered_at',
                                          'delivery_attempts']),
    'shipment_items': ('inventory.shipment_items', ['shipment_id', 'product_id', 'quantity']),
    'picking_tasks': ('inventory.picking_tasks', ['task_id', 'shipment_id', 'product_id', 'quantity', 'status', 'picked_at']),
    'shipment_events': ('inventory.shipment_events', ['event_id', 'shipment_id', 'status', 'occurred_at', 'location', 'detail']),
    # Step 9: product returns of refunded, delivered orders (recorded as they were: import mode).
    'returns': ('inventory.returns', ['return_id', 'shipment_id', 'order_id', 'status', 'reason', 'requested_at', 'decided_at',
                                      'received_at', 'refunded_at', 'refund_cents', 'payment_refund_id']),
    'return_items': ('inventory.return_items', ['return_id', 'product_id', 'quantity', 'unit_price_cents', 'disposition']),
}
EMPTY_TEXT = {'shipment_events': ['location', 'detail']}
LOGISTICS = [('shipment_items', ('shipment_id', 'product_id')), ('picking_tasks', 'task_id'), ('shipment_events', 'event_id')]


def manifest() -> dict:
    path = GENERATED / 'manifest.json'
    if not path.exists():
        raise SystemExit('No generated dataset. Run: python data/volume/generate.py')
    data = json.loads(path.read_text(encoding='utf-8'))
    for relative, expected in data['files'].items():
        if hashlib.sha256((GENERATED / relative).read_bytes()).hexdigest() != expected:
            raise SystemExit('Generated file changed since generation: ' + relative)
    return data


def connect(target: str, autocommit: bool = False) -> psycopg.Connection:
    return db.pg(DATABASES[target], autocommit=autocommit)


def prepare_bench() -> None:
    """Create market_volume and apply the tracked migrations (no service logins, no .env changes)."""
    with db.pg('postgres', autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='market_volume'").fetchone():
            admin.execute('CREATE DATABASE market_volume')
    with connect('bench', autocommit=True) as connection:
        apply_migrations(connection)


def apply_migrations(connection) -> None:
    with connection.transaction():
        connection.execute('CREATE SCHEMA IF NOT EXISTS monitoring')
        connection.execute('''CREATE TABLE IF NOT EXISTS monitoring.schema_migrations
            (version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())''')
    for path in sorted((ROOT / 'data/migrations/postgres').glob('*.sql')):
        content = path.read_text(encoding='utf-8')
        checksum = hashlib.sha256(content.encode()).hexdigest()
        with connection.transaction():
            previous = connection.execute('SELECT checksum FROM monitoring.schema_migrations WHERE version=%s',
                                          (path.name,)).fetchone()
            if previous:
                if previous['checksum'] != checksum:
                    raise RuntimeError('Applied migration changed: ' + path.name)
                continue
            connection.execute(content)
            connection.execute('INSERT INTO monitoring.schema_migrations(version,checksum) VALUES(%s,%s)', (path.name, checksum))
        print('  migration ' + path.name, flush=True)


def stage(connection, name: str) -> int:
    """COPY one generated CSV into a session temp table shaped like its target."""
    table, columns = STAGES[name]
    schema, relation = table.split('.')
    temp = 'stage_' + name
    connection.execute(sql.SQL('CREATE TEMP TABLE IF NOT EXISTS {} (LIKE {}.{} INCLUDING DEFAULTS)').format(
        sql.Identifier(temp), sql.Identifier(schema), sql.Identifier(relation)))
    connection.execute(sql.SQL('TRUNCATE {}').format(sql.Identifier(temp)))
    # An empty CSV field is NULL; text columns declared NOT NULL DEFAULT '' keep it as an empty string.
    keep_empty = sql.SQL(', FORCE_NOT_NULL ({})').format(sql.SQL(',').join(map(sql.Identifier, EMPTY_TEXT[name])))         if name in EMPTY_TEXT else sql.SQL('')
    statement = sql.SQL('COPY {} ({}) FROM STDIN WITH (FORMAT csv, HEADER true{})').format(
        sql.Identifier(temp), sql.SQL(',').join(map(sql.Identifier, columns)), keep_empty)
    with connection.cursor().copy(statement) as copy, (GENERATED / f'postgres/{name}.csv').open('rb') as source:
        while chunk := source.read(1 << 20):
            copy.write(chunk)
    return connection.execute(sql.SQL('SELECT count(*) AS n FROM {}').format(sql.Identifier(temp))).fetchone()['n']


def insert_missing(connection, name: str, key: str | tuple[str, ...], where: sql.Composable | None = None) -> int:
    where = where if where is not None else sql.SQL('true')
    keys = (key,) if isinstance(key, str) else key
    table, columns = STAGES[name]
    schema, relation = table.split('.')
    cols = sql.SQL(',').join(map(sql.Identifier, columns))
    match = sql.SQL(' AND ').join(sql.SQL('t.{k}=s.{k}').format(k=sql.Identifier(k)) for k in keys)
    order = sql.SQL(',').join(sql.SQL('s.{}').format(sql.Identifier(k)) for k in keys)
    statement = sql.SQL('''INSERT INTO {}.{} ({cols}) SELECT {cols} FROM {} s
        WHERE {} AND NOT EXISTS (SELECT 1 FROM {}.{} t WHERE {match}) ORDER BY {order}''').format(
        sql.Identifier(schema), sql.Identifier(relation), sql.Identifier('stage_' + name), where,
        sql.Identifier(schema), sql.Identifier(relation), cols=cols, match=match, order=order)
    return connection.execute(statement).rowcount


def seed_mode(connection) -> None:
    # Historical statuses (PAID, DELIVERED...) are legal only in the audited snapshot-import mode
    # of migration 002/004: database owner + transaction-local flag. Outbox events are not emitted.
    connection.execute("SELECT set_config('market.seed_snapshot','on',true)")


def months(data: dict) -> list[tuple[date, date]]:
    start = date.fromisoformat(data['period']['start']).replace(day=1)
    end = date.fromisoformat(data['period']['end'])
    result = []
    while start <= end:
        following = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        result.append((start, following))
        start = following
    return result


def load_sql(target: str, with_invoices: bool, data: dict) -> dict:
    report = {'target': target, 'database': DATABASES[target], 'started_at': datetime.now(UTC).isoformat(), 'phases': []}

    def phase(label, rows, seconds):
        report['phases'].append({'phase': label, 'rows': rows, 'seconds': round(seconds, 2),
                                 'rows_per_second': round(rows / seconds) if seconds else None})
        print(f'  {label:<34} {rows:>8} rows {seconds:>8.1f} s', flush=True)

    with connect(target, autocommit=True) as connection:
        connection.execute('SELECT pg_advisory_lock(%s)', (LOCK,))
        try:
            began = time.perf_counter()
            staged = sum(stage(connection, name) for name in STAGES if name != 'invoices' or with_invoices)
            phase('COPY into staging tables', staged, time.perf_counter() - began)

            for name, key in [('warehouses', 'warehouse_id'), ('customers', 'customer_id'), ('promo_codes', 'code_id')]:
                began = time.perf_counter()
                with connection.transaction():
                    rows = insert_missing(connection, name, key)
                phase('insert ' + name, rows, time.perf_counter() - began)

            began = time.perf_counter()
            with connection.transaction():
                rows = connection.execute('''INSERT INTO inventory.stock(product_id,warehouse_id,quantity,reserved_quantity)
                    SELECT s.product_id,s.warehouse_id,s.quantity,0 FROM stage_stock s
                    WHERE NOT EXISTS (SELECT 1 FROM inventory.stock t WHERE t.product_id=s.product_id AND t.warehouse_id=s.warehouse_id)
                    ORDER BY s.warehouse_id,s.product_id''').rowcount
            phase('insert stock (capacity trigger)', rows, time.perf_counter() - began)

            totals = {'orders': 0, 'order_items': 0, 'payments': 0, 'invoices': 0, 'promo_redemptions': 0, 'logistics': 0}
            seconds = dict.fromkeys(totals, 0.0)
            for first, following in months(data):
                # Month boundaries in UTC: the generator writes UTC timestamps, the server may run in Europe/Paris.
                low, high = (sql.SQL('{}::timestamptz').format(sql.Literal(f'{d.isoformat()}T00:00:00Z')) for d in (first, following))
                window = sql.SQL('s.created_at >= {} AND s.created_at < {}').format(low, high)
                by_order = sql.SQL('s.order_id IN (SELECT order_id FROM stage_orders o WHERE o.created_at >= {} AND o.created_at < {})').format(low, high)
                by_parcel = sql.SQL('''s.shipment_id IN (SELECT x.shipment_id FROM stage_shipments x WHERE x.order_id IN
                    (SELECT order_id FROM stage_orders o WHERE o.created_at >= {} AND o.created_at < {}))''').format(low, high)
                began = time.perf_counter()
                with connection.transaction():
                    seed_mode(connection)
                    totals['orders'] += insert_missing(connection, 'orders', 'order_id', window)
                    totals['order_items'] += insert_missing(connection, 'order_items', 'order_item_id', by_order)
                    totals['payments'] += insert_missing(connection, 'payments', 'payment_id', by_order)
                    # Same transaction as the orders: discount, minimum and cap are checked at commit (016).
                    totals['promo_redemptions'] += insert_missing(connection, 'promo_redemptions', 'redemption_id', by_order)
                month_seconds = time.perf_counter() - began
                seconds['orders'] += month_seconds
                print(f'    {first:%Y-%m}: orders+lines+payments in {month_seconds:.1f} s', flush=True)
                began = time.perf_counter()
                with connection.transaction():
                    seed_mode(connection)
                    totals['logistics'] += insert_missing(connection, 'shipments', 'shipment_id', by_order)
                    for name, key in LOGISTICS:
                        totals['logistics'] += insert_missing(connection, name, key, by_parcel)
                    totals['logistics'] += insert_missing(connection, 'returns', 'return_id', by_order)
                    by_return = sql.SQL('''s.return_id IN (SELECT x.return_id FROM stage_returns x WHERE x.order_id IN
                        (SELECT order_id FROM stage_orders o WHERE o.created_at >= {} AND o.created_at < {}))''').format(low, high)
                    totals['logistics'] += insert_missing(connection, 'return_items', ('return_id', 'product_id'), by_return)
                logistics_seconds = time.perf_counter() - began
                seconds['logistics'] += logistics_seconds
                print(f'    {first:%Y-%m}: parcels+picking+tracking in {logistics_seconds:.1f} s', flush=True)
                if with_invoices:
                    began = time.perf_counter()
                    with connection.transaction():
                        seed_mode(connection)
                        totals['invoices'] += insert_missing(connection, 'invoices', 'invoice_id', by_order)
                    # The table starts almost empty: refresh its statistics so the next month's
                    # NOT EXISTS probe and invoice checks are planned for its real size.
                    connection.execute('ANALYZE payments.invoices')
                    invoice_seconds = time.perf_counter() - began
                    seconds['invoices'] += invoice_seconds
                    print(f'    {first:%Y-%m}: invoices in {invoice_seconds:.1f} s', flush=True)
            phase('insert orders + lines + payments + codes', totals['orders'] + totals['order_items'] + totals['payments']
                  + totals['promo_redemptions'], seconds['orders'])
            phase('insert parcels + picking + tracking', totals['logistics'], seconds['logistics'])
            if with_invoices:
                phase('insert invoices', totals['invoices'], seconds['invoices'])
            began = time.perf_counter()
            connection.execute('ANALYZE')
            phase('ANALYZE', 0, time.perf_counter() - began)
        finally:
            connection.execute('SELECT pg_advisory_unlock(%s)', (LOCK,))
    report['finished_at'] = datetime.now(UTC).isoformat()
    report['total_seconds'] = round(sum(p['seconds'] for p in report['phases']), 1)
    return report


def analytics_connection():
    """Owner connection to the analytics database, acting as its writer role (as scripts/configure-analytics.py)."""
    config = db.settings()
    connection = psycopg.connect(host=config.get('PG_HOST', '127.0.0.1'), dbname='market_analytics',
                                 user=config['POSTGRES_USER'], password=config['POSTGRES_PASSWORD'], autocommit=True)
    connection.execute('SET ROLE market_analytics_writer')
    return connection


def load_clickstream() -> dict:
    """Step 8: daily shopping funnel history into the analytics database (main target only)."""
    began = time.perf_counter()
    columns = ['day', 'sessions', 'product_views', 'cart_sessions', 'checkout_sessions', 'orders', 'abandoned_carts',
               'abandoned_value_cents', 'source']
    with analytics_connection() as connection, connection.transaction():
        connection.execute('CREATE TEMP TABLE stage_clickstream_daily (LIKE clickstream_daily) ON COMMIT DROP')
        statement = 'COPY stage_clickstream_daily ({}) FROM STDIN WITH (FORMAT csv, HEADER true)'.format(','.join(columns))
        with connection.cursor().copy(statement) as copy, (GENERATED / 'analytics/clickstream_daily.csv').open('rb') as source:
            copy.write(source.read())
        rows = connection.execute('INSERT INTO clickstream_daily SELECT * FROM stage_clickstream_daily '
                                  'ON CONFLICT (day) DO NOTHING').rowcount
    seconds = time.perf_counter() - began
    print(f"  {'insert clickstream_daily (analytics)':<34} {rows:>8} rows {seconds:>8.1f} s", flush=True)
    return {'clickstream_daily_rows': rows, 'seconds': round(seconds, 2)}


def load_pim(limit: int | None) -> dict:
    """Author the volume catalogue in UnoPim (REST) and approve it.

    The catalogue is never written directly to MongoDB/Neo4j: UnoPim owns product content (ADR 0002)
    and the storefront only lists revisions published by product-sync (sync_state READY)."""
    sys.path.insert(0, str(ROOT))
    from product_sync.pim import UnoPim

    began = time.perf_counter()

    def progress(index, total, created, skipped):
        if index % 50 == 0 or index == total:
            elapsed = time.perf_counter() - began
            print(f'  UnoPim: {index}/{total} (created {created}, already present {skipped}) '
                  f'{elapsed / 60:.1f} min, ~{elapsed / index * (total - index) / 60:.0f} min left', flush=True)

    pim = UnoPim()
    try:
        created, skipped = pim.import_volume(limit=limit, progress=progress)
    finally:
        pim.close()
    print('  product-sync now publishes the approved revisions to MongoDB and Neo4j (worker cycle: 15 s).')
    return {'pim_created': created, 'pim_already_present': skipped, 'pim_seconds': round(time.perf_counter() - began, 1)}


# Generated identifiers are contiguous from base+1. Checks stop at base+count: once the dataset is loaded,
# phase2.py advances the identity sequences past it, so live rows (checkouts, test warehouses) legitimately
# take the following identifiers inside the reserved ranges and must not be counted as dataset rows.
RANGES = {
    'customers': ('orders.customers', 'customer_id', 1_000_000),
    'orders': ('orders.orders', 'order_id', 10_000_000),
    'order_items': ('orders.order_items', 'order_item_id', 20_000_000),
    'payments': ('payments.payments', 'payment_id', 30_000_000),
    'invoices': ('payments.invoices', 'invoice_id', 40_000_000),
    'warehouses': ('inventory.warehouses', 'warehouse_id', 100),
    'promo_codes': ('orders.promo_codes', 'code_id', 100),
    'promo_redemptions': ('orders.promo_redemptions', 'redemption_id', 50_000_000),
    'shipments': ('inventory.shipments', 'shipment_id', 60_000_000),
    'picking_tasks': ('inventory.picking_tasks', 'task_id', 70_000_000),
    'shipment_events': ('inventory.shipment_events', 'event_id', 80_000_000),
    'returns': ('inventory.returns', 'return_id', 90_000_000),
}


def bounds(data: dict, name: str) -> tuple[int, int]:
    base = RANGES[name][2]
    return base + 1, base + data['counts'][name]


def count_statement(data: dict, name: str) -> tuple[str, tuple[int, int]]:
    if name == 'stock':
        return 'SELECT count(*) AS n FROM inventory.stock WHERE warehouse_id BETWEEN %s AND %s', bounds(data, 'warehouses')
    if name == 'shipment_items':
        return 'SELECT count(*) AS n FROM inventory.shipment_items WHERE shipment_id BETWEEN %s AND %s', bounds(data, 'shipments')
    if name == 'return_items':
        return 'SELECT count(*) AS n FROM inventory.return_items WHERE return_id BETWEEN %s AND %s', bounds(data, 'returns')
    table, key, _ = RANGES[name]
    return f'SELECT count(*) AS n FROM {table} WHERE {key} BETWEEN %s AND %s', bounds(data, name)


CHECKS = ['customers', 'orders', 'order_items', 'payments', 'invoices', 'stock', 'warehouses', 'promo_codes', 'promo_redemptions',
          'shipments', 'shipment_items', 'picking_tasks', 'shipment_events', 'returns', 'return_items']


def verify(target: str, data: dict, catalog: bool = True) -> bool:
    ok = True

    def check(label, condition, detail=''):
        nonlocal ok
        ok &= bool(condition)
        print(f"  [{'OK' if condition else 'KO'}] {label} {detail}", flush=True)

    with connect(target) as connection:
        for name in CHECKS:
            statement, parameters = count_statement(data, name)
            actual = connection.execute(statement, parameters).fetchone()['n']
            expected = data['counts'][name]
            if name == 'invoices' and actual == 0:
                print(f'  [--] invoices not loaded (optional, see --with-invoices) expected {expected}')
                continue
            check(f'{name} count', actual == expected, f'{actual} / {expected}')
        orders = bounds(data, 'orders')
        mismatched = connection.execute('''SELECT count(*) AS n FROM orders.orders o
            WHERE o.order_id BETWEEN %s AND %s AND o.total_cents <>
            (SELECT coalesce(sum(quantity::bigint*unit_price_cents),0) FROM orders.order_items i WHERE i.order_id=o.order_id)
            - o.discount_cents''', orders).fetchone()['n']
        check('order totals equal their lines minus the promotion discount', mismatched == 0, f'{mismatched} mismatches')
        statuses = {row['status']: row['n'] for row in connection.execute('''SELECT status,count(*) AS n FROM orders.orders
            WHERE order_id BETWEEN %s AND %s GROUP BY status''', orders)}
        check('order status distribution', statuses == data['order_status'], json.dumps(statuses, sort_keys=True))
        revenue = connection.execute('''SELECT coalesce(sum(total_cents),0) AS n FROM orders.orders WHERE order_id BETWEEN %s AND %s
            AND status IN ('PAID','SHIPPED','DELIVERED')''', orders).fetchone()['n']
        check('recognised revenue', revenue == data['recognised_revenue_cents'], f'{revenue / 100:,.2f} EUR')
        codes = bounds(data, 'promo_codes')
        usage = {row['code']: row for row in connection.execute('''SELECT c.code,c.used_count,
            count(r.*) FILTER (WHERE r.status='ACTIVE') AS active,count(r.*) FILTER (WHERE r.status='RELEASED') AS released,
            coalesce(sum(r.discount_cents) FILTER (WHERE r.status='ACTIVE'),0) AS discount
            FROM orders.promo_codes c LEFT JOIN orders.promo_redemptions r USING(code_id)
            WHERE c.code_id BETWEEN %s AND %s GROUP BY c.code_id''', codes)}
        expected = data['promotions']
        matches = all(code in usage and usage[code]['used_count'] == usage[code]['active'] == value['active_uses']
                      and usage[code]['released'] == value['released_uses'] and usage[code]['discount'] == value['discount_cents']
                      for code, value in expected.items())
        check('promotion code usage (used_count = active uses)', matches,
              ', '.join(f"{c} {usage[c]['used_count']}" for c in sorted(usage)))
        parcels = bounds(data, 'shipments')
        unshipped = connection.execute('''SELECT count(*) AS n FROM orders.orders o WHERE o.order_id BETWEEN %s AND %s
            AND o.status IN ('PAID','SHIPPED','DELIVERED','REFUNDED')
            AND NOT EXISTS (SELECT 1 FROM inventory.shipments s WHERE s.order_id=o.order_id AND s.shipment_id BETWEEN %s AND %s)''',
            (*orders, *parcels)).fetchone()['n']
        check('every paid order has its parcels', unshipped == 0, f'{unshipped} orders without parcel')
        # Same totals per (order, warehouse, product) on both sides: each paid line ships exactly once.
        # (orders and inventory are read together only here, by the database owner, to audit the import.)
        mismatch = connection.execute('''WITH bought AS (SELECT i.order_id,i.warehouse_id,i.product_id,sum(i.quantity) AS q
              FROM orders.order_items i JOIN orders.orders o USING(order_id) WHERE o.order_id BETWEEN %s AND %s
               AND o.status IN ('PAID','SHIPPED','DELIVERED','REFUNDED') GROUP BY 1,2,3),
            shipped AS (SELECT s.order_id,s.warehouse_id,i.product_id,sum(i.quantity) AS q FROM inventory.shipments s
              JOIN inventory.shipment_items i USING(shipment_id) WHERE s.shipment_id BETWEEN %s AND %s GROUP BY 1,2,3)
            SELECT count(*) AS n FROM bought b FULL JOIN shipped s USING(order_id,warehouse_id,product_id)
            WHERE b.q IS DISTINCT FROM s.q''', (*orders, *parcels)).fetchone()['n']
        check('parcels hold exactly the paid lines', mismatch == 0, f'{mismatch} mismatches')
        by_status = {r['status']: r['n'] for r in connection.execute('''SELECT status,count(*) AS n FROM inventory.shipments
            WHERE shipment_id BETWEEN %s AND %s GROUP BY status''', parcels)}
        check('parcel status distribution', by_status == data['logistics']['parcels_by_status'], json.dumps(by_status, sort_keys=True))
        late = connection.execute('''SELECT count(*) FILTER (WHERE delivered_at>promised_at)::float/greatest(count(*),1) AS rate
            FROM inventory.shipments WHERE shipment_id BETWEEN %s AND %s AND status='DELIVERED' ''', parcels).fetchone()['rate']
        print(f'  [..] delivered parcels late against their promise: {100 * late:.1f} %')
        if 'returns' in data['counts']:
            # Each refunded, delivered order: its returns refund exactly what was paid, from its own parcels.
            mismatched = connection.execute('''SELECT count(*) AS n FROM (
                SELECT r.order_id, sum(r.refund_cents) AS refunded, min(o.total_cents) AS paid,
                       bool_and(s.order_id = r.order_id AND s.status = 'DELIVERED') AS own_parcels
                FROM inventory.returns r JOIN orders.orders o USING (order_id) JOIN inventory.shipments s USING (shipment_id)
                WHERE r.return_id BETWEEN %s AND %s GROUP BY r.order_id) t
                WHERE refunded <> paid OR NOT own_parcels''', bounds(data, 'returns')).fetchone()['n']
            check('returns refund exactly what was paid, from delivered parcels', mismatched == 0, f'{mismatched} orders')
        busiest = data['busiest_days'][0]
        peak = connection.execute('''SELECT count(*) AS n FROM orders.orders WHERE order_id BETWEEN %s AND %s
            AND (created_at AT TIME ZONE 'UTC')::date = %s''', (*orders, busiest['date'])).fetchone()['n']
        check(f"peak day {busiest['date']} ({busiest['event']})", peak == busiest['orders'], f'{peak} orders')
        for row in connection.execute('''SELECT w.warehouse_id,w.name,w.capacity_units,coalesce(sum(s.quantity),0) AS used
            FROM inventory.warehouses w LEFT JOIN inventory.stock s USING(warehouse_id)
            WHERE w.warehouse_id BETWEEN %s AND %s GROUP BY w.warehouse_id ORDER BY w.warehouse_id''', bounds(data, 'warehouses')):
            print(f"  [..] {row['name']:<22} utilisation {100 * row['used'] / row['capacity_units']:.1f} %")
        if target == 'main':
            # The tracked V3 fixtures (ids below the volume ranges) must be left exactly as they were.
            fixture = connection.execute('''SELECT (SELECT count(*) FROM orders.orders WHERE order_id < 10000001) AS orders,
                (SELECT count(*) FROM orders.customers WHERE customer_id < 1000001) AS customers,
                (SELECT count(*) FROM inventory.warehouses WHERE warehouse_id < 101) AS warehouses''').fetchone()
            print(f"  [..] tracked fixtures still present: {fixture['orders']} orders, {fixture['customers']} customers, "
                  f"{fixture['warehouses']} warehouses")
        connection.rollback()
    if target == 'main':
        with analytics_connection() as connection:
            days = connection.execute("SELECT count(*), coalesce(sum(abandoned_carts),0) FROM clickstream_daily "
                                      "WHERE source='generated_history'").fetchone()
        expected = data['clickstream']
        ok_days = days[0] == expected['days'] and days[1] == expected['abandoned_carts']
        ok &= ok_days
        print(f"  [{'OK' if ok_days else 'KO'}] clickstream_daily (analytics) {days[0]} / {expected['days']} days, "
              f"{days[1]} abandoned carts, abandonment {100 * expected['abandonment_rate']:.1f} %")
    if target == 'main' and catalog:
        # Publication is asynchronous (UnoPim -> product-sync): report progress, it is not an error.
        with db.mongo() as client:
            ready = client.market_catalog.products.count_documents(
                {'product_id': {'$gte': 100001, '$lte': 199999}, 'sync_state': 'READY'})
        edges = db.query("MATCH (:Product)-[r:COMPATIBLE {provenance:'volume_rule_engine_v1'}]->(:Product) "
                         "WHERE r.validation_status='RULE_VALIDATED' RETURN count(r) AS n")[0]['n']
        print(f"  [..] catalogue published by product-sync: {ready} / {data['counts']['products']} products, "
              f"{edges} / {data['counts']['compatibility_edges']} validated compatibility edges")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['load', 'verify'])
    parser.add_argument('--target', choices=list(DATABASES), required=True)
    parser.add_argument('--with-invoices', action='store_true',
                        help='also load ~190 000 invoices (slow before the trigger optimisation of step 2)')
    parser.add_argument('--skip-catalog', action='store_true', help='main target: do not author the catalogue in UnoPim')
    parser.add_argument('--pim-limit', type=int, help='main target: author only the first N products in UnoPim')
    args = parser.parse_args()
    data = manifest()
    if args.action == 'load':
        print(f"Loading {data['dataset']} (seed {data['seed']}) into target '{args.target}'", flush=True)
        if args.target == 'bench':
            prepare_bench()
        report = load_sql(args.target, args.with_invoices, data)
        if args.target == 'main':
            report['clickstream'] = load_clickstream()
        if args.target == 'main' and not args.skip_catalog:
            report['catalog'] = load_pim(args.pim_limit)
        report['dataset'] = {k: data[k] for k in ('dataset', 'seed', 'scale', 'counts')}
        path = ROOT / f'data/volume/reports/load-{args.target}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
        print(f"Done in {report['total_seconds']} s (report: {path.relative_to(ROOT)})")
    if args.action == 'verify' or args.action == 'load':
        print('Verification:')
        if not verify(args.target, data, catalog=not args.skip_catalog):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
