"""On-demand interactive SQL over the lakehouse (step 12d): DuckDB reads the Delta tables in MinIO.

A second compute engine on the same object storage as the Spark batch job: no JVM, no copy of the
data, read-only MinIO account (lakehouse-sql). It starts, answers, and exits.

    docker compose --profile sql run --rm lakehouse-sql "SELECT * FROM overview"
    docker compose --profile sql run --rm lakehouse-sql --report top-products
    docker compose --profile sql run --rm lakehouse-sql --format json "SELECT ..."

Views (one per Delta table, read in place with delta_scan):
- current release: `<gold table>` for every consumption table (overview, product_performance, ...)
  and `<source table>` for every curated table (orders, order_lines, payments, ...);
- all releases: `history_<table>`, to compare releases (the immutable releases are the time axis);
- `releases`: every release with its snapshot time.
Only read statements are accepted; writes are also refused by the storage account itself.
"""
import argparse
import json
import os
import re
import sys
import time

BUCKET = os.environ.get('ANALYTICS_BUCKET', 'market-lakehouse')
CURATED = ['orders', 'order_lines', 'customers', 'payments', 'refunds', 'inventory', 'warehouses',
           'classification', 'promo_redemptions', 'promo_codes']
GOLD = ['overview', 'revenue_daily', 'revenue_monthly', 'revenue_quarterly', 'orders_hourly', 'orders_daily',
        'orders_monthly', 'orders_quarterly', 'product_performance', 'inventory_snapshot', 'customers_daily',
        'customer_activity', 'order_status', 'promo_performance']
READ_ONLY = re.compile(r'^\s*(select|with|from|describe|show|summarize|explain|pivot|unpivot|values)\b', re.IGNORECASE)
FORBIDDEN = re.compile(r'\b(copy|attach|detach|install|load|create|insert|update|delete|drop|alter|export|import|'
                       r'set|reset|pragma|call|checkpoint|vacuum|secret|use)\b', re.IGNORECASE)
REPORTS = {
    'top-products': '''SELECT product_id, name, category, sum(units_sold) AS units_sold,
            round(sum(net_cents) / 100.0, 2) AS net_eur
        FROM product_performance GROUP BY ALL ORDER BY net_eur DESC LIMIT 10''',
    'revenue-by-month': '''SELECT period, round(gross_cents / 100.0, 2) AS gross_eur,
            round(refunded_cents / 100.0, 2) AS refunded_eur, round(net_cents / 100.0, 2) AS net_eur
        FROM revenue_monthly ORDER BY period''',
    'black-friday': '''SELECT CAST(created_at AS DATE) AS day, count(*) AS orders,
            round(sum(total_cents) / 100.0, 2) AS revenue_eur
        FROM orders WHERE created_at >= TIMESTAMP '2025-11-21' AND created_at < TIMESTAMP '2025-12-06'
        GROUP BY ALL ORDER BY day''',
    'releases': 'SELECT release_id, snapshot_at, orders FROM releases ORDER BY snapshot_at DESC',
}

class QueryRefused(ValueError):
    pass


def check_read_only(statement):
    """Accept one read statement only (defence in depth: the MinIO account cannot write anyway)."""
    body = re.sub(r"'(?:[^']|'')*'", "''", statement)          # ignore string literals
    body = re.sub(r'--[^\n]*|/\*.*?\*/', ' ', body, flags=re.DOTALL).strip().rstrip(';')
    if ';' in body:
        raise QueryRefused('one statement at a time')
    if not READ_ONLY.match(body) or FORBIDDEN.search(body):
        raise QueryRefused('read-only engine: only SELECT/WITH/DESCRIBE/SUMMARIZE/EXPLAIN are accepted')
    return statement


def table(zone, name):
    return f"delta_scan('s3://{BUCKET}/{zone}/{name}')"


def view_statements():
    """Views over the Delta tables; the current release is the latest snapshot of curated/orders."""
    statements = [
        f'''CREATE VIEW releases AS SELECT release_id, max(observed_at) AS snapshot_at, count(*) AS orders
            FROM {table('curated', 'orders')} GROUP BY release_id''',
        'CREATE VIEW current_release AS SELECT release_id FROM releases ORDER BY snapshot_at DESC LIMIT 1',
    ]
    # Raw clickstream events (append-only, no releases): one view over the whole zone.
    statements.append(f'CREATE VIEW clickstream AS SELECT * FROM {table("raw", "clickstream")}')
    for zone, names in (('curated', CURATED), ('consumption', GOLD)):
        for name in names:
            statements.append(f'CREATE VIEW history_{name} AS SELECT * FROM {table(zone, name)}')
            statements.append(f'''CREATE VIEW {name} AS SELECT * EXCLUDE (release_id{', row_key' if zone ==
                'consumption' else ''}) FROM history_{name} WHERE release_id = (SELECT release_id FROM current_release)''')
    return statements


def connect():
    import duckdb
    con = duckdb.connect(config={'autoinstall_known_extensions': 'false', 'autoload_known_extensions': 'true'})
    con.execute('LOAD httpfs')
    con.execute('LOAD delta')
    endpoint = os.environ.get('ANALYTICS_S3_ENDPOINT', 'http://minio:9000')
    con.execute("""CREATE SECRET lake (TYPE S3, KEY_ID $key, SECRET $secret, ENDPOINT $endpoint,
        URL_STYLE 'path', USE_SSL false, REGION 'us-east-1')""",
                {'key': os.environ['ANALYTICS_S3_ACCESS_KEY'], 'secret': os.environ['ANALYTICS_S3_SECRET_KEY'],
                 'endpoint': endpoint.removeprefix('http://').removeprefix('https://')})
    for statement in view_statements():
        con.execute(statement)
    con.execute('SET lock_configuration = true')  # the session can no longer change secrets or settings
    return con


def peak_rss_mb():
    try:
        import resource
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def run(statement, output='table'):
    check_read_only(statement)
    began = time.monotonic()
    con = connect()
    ready = time.monotonic()
    result = con.execute(statement)
    columns = [d[0] for d in result.description]
    rows = result.fetchall()
    finished = time.monotonic()
    timing = {'setup_s': round(ready - began, 3), 'query_s': round(finished - ready, 3), 'row_count': len(rows),
              'peak_rss_mb': peak_rss_mb()}
    if output == 'json':
        print(json.dumps({'columns': columns, 'rows': rows, **timing}, default=str))
    else:
        widths = [max(len(str(c)), *(len(str(r[i])) for r in rows[:200])) for i, c in enumerate(columns)]
        print('  '.join(str(c).ljust(w) for c, w in zip(columns, widths, strict=True)))
        for row in rows[:200]:
            print('  '.join(str(v).ljust(w) for v, w in zip(row, widths, strict=True)))
        print(f"-- {timing['row_count']} row(s), query {timing['query_s']} s, setup {timing['setup_s']} s", file=sys.stderr)
    return timing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('statement', nargs='?')
    parser.add_argument('--report', choices=sorted(REPORTS))
    parser.add_argument('--format', choices=['table', 'json'], default='table')
    args = parser.parse_args(argv)
    statement = REPORTS[args.report] if args.report else args.statement
    if not statement:
        parser.error('give a SQL statement or --report')
    try:
        run(statement, args.format)
    except QueryRefused as exc:
        print(json.dumps({'status': 'REFUSED', 'error': str(exc)}))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
