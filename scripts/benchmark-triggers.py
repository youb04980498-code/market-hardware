"""Reproducible before/after benchmark of the PostgreSQL business triggers (step 2).

Each run builds its own throw-away database (market_volume_<label>) from the tracked migrations,
optionally stopping at a given migration, then loads the generated volume dataset and measures:

  load         orders + lines + payments (seed snapshot mode), then invoices month by month
               until a time budget is spent (the pre-optimisation invoice check is quadratic)
  concurrency  reservation cycles (reserve 1 unit, then release it) by 1/10/50 concurrent
               clients on the same warehouse: throughput, latency, lock waits
  functions    pg_stat_user_functions (track_functions=all) per phase
  plans        EXPLAIN (ANALYZE, BUFFERS) of the queries run by the invoice and capacity checks

The application database (market_db) is never touched.

Usage (repository root, platform running, volume generated):
    python scripts/benchmark-triggers.py run --label before --until 014
    python scripts/benchmark-triggers.py run --label after
    python scripts/benchmark-triggers.py compare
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
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import volume  # reuses the tracked loader: staging, seed mode, month windows

EVIDENCE = ROOT / 'docs/evidence/etape2-triggers'
WAREHOUSE = 104  # Strasbourg Entzheim, the fullest volume warehouse (91.5 %)
ORDER_BASE = 900_000_000  # synthetic reservation order ids, far above every dataset range
FUNCTIONS = ['check_invoice', 'guard_capacity', 'touch_stock', 'check_reserved', 'check_order_total',
             'reserve_stock', 'audit_change', 'emit_event', 'guard_item_snapshot', 'validate_line_snapshot',
             'guard_status', 'guard_initial_status', 'consume_promo', 'check_order_discount', 'guard_promo_redemption',
             'guard_promo_code', 'release_promo', 'guard_discount']


def database(label: str) -> str:
    name = 'market_volume_' + label
    if not name.replace('_', '').isalnum():
        raise SystemExit('Label must be alphanumeric')
    return name


def create_database(name: str, until: str | None) -> list[str]:
    with volume.db.pg('postgres', autocommit=True) as admin:
        admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(name)))
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        admin.execute(sql.SQL("ALTER DATABASE {} SET track_functions='all'").format(sql.Identifier(name)))
    applied = []
    with volume.db.pg(name, autocommit=True) as connection:
        connection.execute('CREATE SCHEMA IF NOT EXISTS monitoring')
        connection.execute('''CREATE TABLE IF NOT EXISTS monitoring.schema_migrations
            (version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())''')
        for path in sorted((ROOT / 'data/migrations/postgres').glob('*.sql')):
            if until and path.name[:3] > until:
                continue
            content = path.read_text(encoding='utf-8')
            with connection.transaction():
                connection.execute(content)
                connection.execute('INSERT INTO monitoring.schema_migrations(version,checksum) VALUES(%s,%s)',
                                   (path.name, hashlib.sha256(content.encode()).hexdigest()))
            applied.append(path.name)
    return applied


def function_stats(connection) -> dict:
    rows = connection.execute('''SELECT schemaname||'.'||funcname AS name, calls, total_time, self_time
        FROM pg_stat_user_functions WHERE funcname = ANY(%s) ORDER BY total_time DESC''', (FUNCTIONS,)).fetchall()
    return {r['name']: {'calls': r['calls'], 'total_ms': round(r['total_time'], 1), 'self_ms': round(r['self_time'], 1)}
            for r in rows}


def reset_stats(connection) -> None:
    connection.execute('SELECT pg_stat_reset()')


def snapshot_stats(name: str) -> dict:
    # Function statistics are flushed by the backends that ran the triggers; read them from a fresh session.
    time.sleep(1.2)
    with volume.db.pg(name, autocommit=True) as connection:
        connection.execute('SELECT pg_stat_clear_snapshot()')
        return function_stats(connection)


def load(name: str, label: str, data: dict, invoice_budget: float) -> dict:
    volume.DATABASES[label] = name
    with volume.db.pg(name, autocommit=True) as connection:
        reset_stats(connection)
    report = volume.load_sql(label, False, data)
    order_functions = snapshot_stats(name)
    with volume.db.pg(name, autocommit=True) as connection:
        reset_stats(connection)
    time.sleep(1.2)
    months, spent, loaded = [], 0.0, 0
    with volume.connect(label, autocommit=True) as connection:
        volume.stage(connection, 'orders')
        volume.stage(connection, 'invoices')
        for first, following in volume.months(data):
            if spent >= invoice_budget:
                break
            low, high = (sql.SQL('{}::timestamptz').format(sql.Literal(f'{d.isoformat()}T00:00:00Z')) for d in (first, following))
            by_order = sql.SQL('s.order_id IN (SELECT order_id FROM stage_orders o WHERE o.created_at >= {} AND o.created_at < {})').format(low, high)
            began = time.perf_counter()
            with connection.transaction():
                volume.seed_mode(connection)
                rows = volume.insert_missing(connection, 'invoices', 'invoice_id', by_order)
            seconds = time.perf_counter() - began
            spent += seconds
            loaded += rows
            months.append({'month': f'{first:%Y-%m}', 'rows': rows, 'seconds': round(seconds, 2),
                           'cumulative_invoices': loaded})
            print(f'    {first:%Y-%m}: {rows} invoices in {seconds:.1f} s (cumulative {loaded})', flush=True)
    return {'phases': report['phases'], 'order_functions': order_functions,
            'orders_lines_payments_seconds': next(p['seconds'] for p in report['phases'] if p['phase'].startswith('insert orders')),
            'orders_lines_payments_rows': next(p['rows'] for p in report['phases'] if p['phase'].startswith('insert orders')),
            'invoices': {'budget_seconds': invoice_budget, 'loaded': loaded, 'expected': data['counts']['invoices'],
                         'seconds': round(spent, 1), 'complete': loaded == data['counts']['invoices'], 'months': months},
            'invoice_functions': snapshot_stats(name)}


class Level:
    """One concurrency level: each client reserves then releases one unit of its own product."""

    def __init__(self, name: str, orders):
        self.name, self.orders = name, orders
        self.latencies: list[float] = []
        self.errors: list[str] = []
        self.waiters: list[int] = []
        self.stop = threading.Event()

    @staticmethod
    def sequence():
        lock, numbers = threading.Lock(), iter(range(ORDER_BASE, ORDER_BASE + 10**8))

        def following():
            with lock:
                return next(numbers)
        return following

    def client(self, product_id: int) -> None:
        with volume.db.pg(self.name, autocommit=True) as connection:
            while not self.stop.is_set():
                order_id = self.orders()
                began = time.perf_counter()
                try:
                    with connection.transaction():
                        connection.execute('''INSERT INTO inventory.reservations(order_id,product_id,warehouse_id,quantity,status)
                            VALUES(%s,%s,%s,1,'ACTIVE')''', (order_id, product_id, WAREHOUSE))
                    with connection.transaction():
                        connection.execute("UPDATE inventory.reservations SET status='RELEASED' WHERE order_id=%s",
                                           (order_id,))
                except psycopg.Error as exc:  # recorded, the benchmark keeps running
                    self.errors.append(type(exc).__name__ + ': ' + str(exc).splitlines()[0])
                    continue
                self.latencies.append(time.perf_counter() - began)

    def sampler(self) -> None:
        with volume.db.pg(self.name, autocommit=True) as connection:
            while not self.stop.is_set():
                row = connection.execute('''SELECT count(*) FILTER (WHERE wait_event_type='Lock') AS waiters
                    FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()''').fetchone()
                self.waiters.append(row['waiters'])
                time.sleep(0.05)

    def run(self, products: list[int], seconds: float) -> float:
        threads = [threading.Thread(target=self.client, args=(p,)) for p in products]
        threads.append(threading.Thread(target=self.sampler))
        for thread in threads:
            thread.start()
        began = time.perf_counter()
        time.sleep(seconds)
        self.stop.set()
        for thread in threads:
            thread.join()
        return time.perf_counter() - began


def concurrency(name: str, levels: list[int], seconds: float) -> list[dict]:
    with volume.db.pg(name, autocommit=True) as connection:
        products = [r['product_id'] for r in connection.execute(
            '''SELECT product_id FROM inventory.stock WHERE warehouse_id=%s AND quantity-reserved_quantity>=1
               ORDER BY product_id''', (WAREHOUSE,))]
    if len(products) < max(levels):
        raise SystemExit('Not enough stock rows in the benchmark warehouse')
    results = []
    orders = Level.sequence()
    for clients in levels:
        with volume.db.pg(name, autocommit=True) as connection:
            reset_stats(connection)
        time.sleep(1.2)
        level = Level(name, orders)
        elapsed = level.run(products[:clients], seconds)
        latencies, errors = level.latencies, level.errors
        ordered = sorted(latencies)
        waiters = level.waiters or [0]
        result = {
            'clients': clients, 'seconds': round(elapsed, 1), 'cycles': len(latencies),
            'cycles_per_second': round(len(latencies) / elapsed, 1),
            'latency_ms_p50': round(1000 * statistics.median(ordered), 1) if ordered else None,
            'latency_ms_p95': round(1000 * ordered[int(0.95 * (len(ordered) - 1))], 1) if ordered else None,
            'lock_waiters_avg': round(statistics.mean(waiters), 2), 'lock_waiters_max': max(waiters),
            'samples_with_lock_wait_pct': round(100 * sum(1 for w in waiters if w) / len(waiters), 1),
            'errors': len(errors), 'first_errors': sorted(set(errors))[:3],
            'functions': snapshot_stats(name)}
        print(f"  {clients:>3} clients: {result['cycles_per_second']:>7} cycles/s  p50 {result['latency_ms_p50']} ms  "
              f"p95 {result['latency_ms_p95']} ms  lock waiters avg {result['lock_waiters_avg']} max {result['lock_waiters_max']}  "
              f"errors {len(errors)}", flush=True)
        results.append(result)
    return results


PLANS = {
    'invoice_check_global': '''SELECT EXISTS(SELECT 1 FROM payments.invoices i JOIN payments.payments p USING(payment_id)
        WHERE p.status NOT IN ('SUCCEEDED','REFUNDED') OR i.order_id<>p.order_id OR i.total_cents<>p.amount_cents)''',
    'invoice_check_targeted': '''SELECT EXISTS(SELECT 1 FROM payments.invoices i JOIN payments.payments p USING(payment_id)
        WHERE i.payment_id=(SELECT min(payment_id) FROM payments.invoices)
          AND (p.status NOT IN ('SUCCEEDED','REFUNDED') OR i.order_id<>p.order_id OR i.total_cents<>p.amount_cents))''',
    'capacity_sum_per_warehouse': f'SELECT coalesce(sum(quantity),0) FROM inventory.stock WHERE warehouse_id={WAREHOUSE}',
    'active_reservations_sum': f'''SELECT coalesce(sum(quantity),0) FROM inventory.reservations
        WHERE product_id=(SELECT min(product_id) FROM inventory.stock WHERE warehouse_id={WAREHOUSE})
          AND warehouse_id={WAREHOUSE} AND status='ACTIVE' ''',
}


def plans(name: str) -> dict:
    result = {}
    with volume.db.pg(name, autocommit=True) as connection:
        connection.execute('ANALYZE')
        for key, statement in PLANS.items():
            rows = connection.execute('EXPLAIN (ANALYZE, BUFFERS) ' + statement).fetchall()
            result[key] = [next(iter(r.values())) for r in rows]
    return result


def run(args) -> None:
    data = volume.manifest()
    name = database(args.label)
    print(f'Benchmark {args.label}: database {name}, migrations until {args.until or "latest"}', flush=True)
    report = {'label': args.label, 'database': name, 'started_at': datetime.now(UTC).isoformat(),
              'host': {'platform': platform.platform(), 'python': platform.python_version()},
              'dataset': {k: data[k] for k in ('dataset', 'seed', 'scale')}}
    report['migrations'] = create_database(name, args.until)
    with volume.db.pg(name, autocommit=True) as connection:
        report['postgres'] = connection.execute('SHOW server_version').fetchone()['server_version']
    report['load'] = load(name, args.label, data, args.invoice_budget)
    print('Concurrent reservation cycles on warehouse', WAREHOUSE, flush=True)
    report['concurrency'] = concurrency(name, args.clients, args.seconds)
    report['plans'] = plans(name)
    report['finished_at'] = datetime.now(UTC).isoformat()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / f'{args.label}.json'
    path.write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print('Report:', path.relative_to(ROOT))
    if not args.keep:
        with volume.db.pg('postgres', autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(name)))


def invoice_rate(report: dict) -> float:
    invoices = report['load']['invoices']
    return invoices['loaded'] / invoices['seconds'] if invoices['seconds'] else 0.0


def compare(args) -> None:
    before = json.loads((EVIDENCE / 'before.json').read_text(encoding='utf-8'))
    after = json.loads((EVIDENCE / 'after.json').read_text(encoding='utf-8'))

    def ratio(a, b):
        return f'x{b / a:.1f}' if a and b else 'n/a'

    lines = ['# Étape 2 — mesures avant/après des triggers', '',
             (f"Généré par `scripts/benchmark-triggers.py compare` à partir de `before.json` "
              f"({before['started_at'][:16]}) et `after.json` ({after['started_at'][:16]})."),
             (f"PostgreSQL {after['postgres']}, jeu `{after['dataset']['dataset']}` (graine {after['dataset']['seed']}), "
              f"base isolée par variante (`market_volume_<label>`)."), '',
             '## Chargement', '', '| Mesure | Avant | Après | Gain |', '|---|---|---|---|']
    a, b = before['load'], after['load']
    lines.append(f"| Commandes + lignes + paiements ({a['orders_lines_payments_rows']} lignes) | "
                 f"{a['orders_lines_payments_seconds']} s | {b['orders_lines_payments_seconds']} s | "
                 f"{ratio(b['orders_lines_payments_seconds'], a['orders_lines_payments_seconds'])} |")
    ia, ib = a['invoices'], b['invoices']
    lines.append(f"| Factures chargées (budget {ia['budget_seconds']:.0f} s) | {ia['loaded']} / {ia['expected']} en {ia['seconds']} s | "
                 f"{ib['loaded']} / {ib['expected']} en {ib['seconds']} s | — |")
    lines.append(f"| Débit factures | {invoice_rate(before):.0f} /s | {invoice_rate(after):.0f} /s | "
                 f"{ratio(invoice_rate(before), invoice_rate(after))} |")
    lines += ['', 'Factures, mois par mois (le coût « avant » croît avec le nombre de factures déjà présentes) :', '',
              '| Mois | Avant (s) | Après (s) |', '|---|---|---|']
    after_months = {m['month']: m for m in ib['months']}
    for month in ia['months'] + [m for m in ib['months'] if m['month'] not in {x['month'] for x in ia['months']}]:
        before_month = next((m for m in ia['months'] if m['month'] == month['month']), None)
        lines.append(f"| {month['month']} | {before_month['seconds'] if before_month else 'non chargé'} | "
                     f"{after_months[month['month']]['seconds'] if month['month'] in after_months else '—'} |")
    lines += ['', f'## Réservations concurrentes (entrepôt {WAREHOUSE}, un produit distinct par client)', '',
              '| Clients | Cycles/s avant | Cycles/s après | p95 avant | p95 après | Attentes de verrou max avant | après | Erreurs avant / après |',
              '|---|---|---|---|---|---|---|---|']
    for x, y in zip(before['concurrency'], after['concurrency'], strict=True):
        lines.append(f"| {x['clients']} | {x['cycles_per_second']} | {y['cycles_per_second']} | {x['latency_ms_p95']} ms | "
                     f"{y['latency_ms_p95']} ms | {x['lock_waiters_max']} | {y['lock_waiters_max']} | {x['errors']} / {y['errors']} |")
    lines += ['', '## Temps passé dans les fonctions de trigger', '']
    for title, key_a, key_b in [('Chargement des commandes, lignes et paiements', a['order_functions'], b['order_functions']),
                                ('Chargement des factures', a['invoice_functions'], b['invoice_functions']),
                                (f"Réservations, {before['concurrency'][-1]['clients']} clients",
                                 before['concurrency'][-1]['functions'], after['concurrency'][-1]['functions'])]:
        lines += [f'### {title}', '', '| Fonction | Appels avant | Total avant (ms) | Appels après | Total après (ms) |', '|---|---|---|---|---|']
        for function in sorted(set(key_a) | set(key_b), key=lambda f: -(key_a.get(f, {}).get('total_ms', 0))):
            fa, fb = key_a.get(function, {}), key_b.get(function, {})
            if not fa.get('calls') and not fb.get('calls'):
                continue
            lines.append(f"| `{function}` | {fa.get('calls', 0)} | {fa.get('total_ms', 0)} | {fb.get('calls', 0)} | {fb.get('total_ms', 0)} |")
        lines.append('')
    lines += ['## Plans d\'exécution (après chargement)', '',
              ("`invoice_check_global` est la requête que l'ancien trigger exécutait **pour chaque facture** écrite ; "
               "`invoice_check_targeted` est celle de la migration 015. Les deux sont exécutées sur chaque base : "
               "« avant » ne contient que les factures chargées dans le budget, « après » contient l'année complète, "
               "ce qui montre le coût par ligne qu'aurait l'ancien contrôle à pleine échelle."), '']
    for key in PLANS:
        lines += [f'### `{key}`', '', 'Avant :', '', '```', *before['plans'][key], '```', '', 'Après :', '', '```',
                  *after['plans'][key], '```', '']
    path = EVIDENCE / 'report.md'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('Report:', path.relative_to(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    runner = sub.add_parser('run')
    runner.add_argument('--label', required=True)
    runner.add_argument('--until', help='apply migrations up to this number only (e.g. 014)')
    runner.add_argument('--invoice-budget', type=float, default=600.0, help='seconds spent loading invoices')
    runner.add_argument('--clients', type=lambda s: [int(x) for x in s.split(',')], default=[1, 10, 50])
    runner.add_argument('--seconds', type=float, default=20.0, help='duration of each concurrency level')
    runner.add_argument('--keep', action='store_true', help='keep the benchmark database afterwards')
    sub.add_parser('compare')
    args = parser.parse_args()
    if args.action == 'run':
        run(args)
    else:
        compare(args)


if __name__ == '__main__':
    main()
