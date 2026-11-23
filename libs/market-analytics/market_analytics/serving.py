"""Bounded filtering and rollup over already materialized Gold records, not Spark/transactional SQL."""
import threading
from collections import defaultdict
from datetime import UTC, datetime

from market_analytics.config import connect, env

# Step 17: the release document is parsed once per release and shared by every request of the process.
# At volume it weighs about 200 MiB once parsed (60 MB of JSON, about 400 MiB at the parsing peak): parsed
# on every request, health checks included, it kept the API above its memory limit, killed in a loop.
# Readers never modify it (reports work on copies).
_CACHE = {'release_id': None, 'document': None}
_LOCK = threading.Lock()
# A report over a period is a pure function of the immutable release: computed once per (release, period).
# At volume one all-time report scans about 380 000 rows in Python (3 to 6 s); concurrent staff requests
# queued behind each other until they timed out.
_REPORTS = {}
_REPORT_LOCK = threading.Lock()
REPORT_CACHE_SIZE = 32


def status():
    """The current release pointer and the pipeline state, without the document (cheap)."""
    with connect('api') as conn:
        release = conn.execute('SELECT c.release_id,r.published_at FROM current_release c '
                               'JOIN releases r USING(release_id)').fetchone()
        pipeline = conn.execute('SELECT * FROM pipeline_status WHERE singleton').fetchone()
    return release, pipeline


def freshness(pipeline):
    success = pipeline['last_success_at'] if pipeline else None
    age = (datetime.now(UTC) - success).total_seconds() if success else None
    stale = (age is None or age > int(env().get('ANALYTICS_STALE_SECONDS', '180')) or bool(pipeline['error_code'])
             or pipeline['state'] not in ('RUNNING', 'REFRESHING'))
    return success, age, stale


def document(release_id, fetch=None):
    """The parsed document of this release, parsed at most once while it stays current."""
    with _LOCK:
        if _CACHE['release_id'] != release_id:
            _CACHE.update(release_id=None, document=None)  # free the former release before parsing the next one
            with _REPORT_LOCK:
                _REPORTS.clear()
            parsed = (fetch or fetch_document)(release_id)
            if parsed is None:
                raise LookupError('ANALYTICS_NOT_READY')
            _CACHE.update(release_id=release_id, document=parsed)
        return _CACHE['document']


def fetch_document(release_id):
    with connect('api') as conn:
        row = conn.execute('SELECT document FROM releases WHERE release_id=%s', (release_id,)).fetchone()
    return row['document'] if row else None


def current():
    release, pipeline = status()
    if not release:
        raise LookupError('ANALYTICS_NOT_READY')
    doc = document(release['release_id'])
    success, age, stale = freshness(pipeline)
    return doc, {'release_id': doc['release_id'], 'snapshot_at': doc['snapshot_at'],
        'last_refresh_at': success, 'published_at': release['published_at'], 'freshness_seconds': age,
        'stale': stale,
        'pipeline_state': pipeline['state'] if pipeline else 'UNKNOWN', 'error_code': pipeline['error_code'] if pipeline else None,
        'currency': 'EUR', 'timezone': 'UTC', 'revenue_basis': doc['revenue_basis'],
        'classification_basis': doc['classification_basis']}


def cached_report(doc, start=None, end=None):
    """report_for_period, computed once per (release, period) and shared read-only by every request."""
    key = (doc['release_id'], start, end)
    with _REPORT_LOCK:  # concurrent first requests for one period compute it once
        if key not in _REPORTS:
            if len(_REPORTS) >= REPORT_CACHE_SIZE:
                _REPORTS.pop(next(iter(_REPORTS)))  # the oldest period
            _REPORTS[key] = report_for_period(doc, start, end)
        return _REPORTS[key]


def health():
    """Liveness and freshness from the release pointer only: never parses the document."""
    release, pipeline = status()
    if not release:
        raise LookupError('ANALYTICS_NOT_READY')
    return {'release_id': release['release_id'], 'stale': freshness(pipeline)[2]}


def in_period(date, start=None, end=None):
    return (not start or date >= start) and (not end or date < end)


def selected(document, table, start=None, end=None):
    return [r for r in document['tables'][table] if in_period(r['date'], start, end)]


def rollup(records, keys, amounts):
    result = {}
    for row in records:
        key = tuple(row[k] for k in keys)
        target = result.setdefault(key, {**{k: row[k] for k in keys}, **dict.fromkeys(amounts, 0)})
        for field in amounts:
            target[field] += row[field]
    return list(result.values())


def report_for_period(doc, start=None, end=None):
    revenue = selected(doc, 'revenue_daily', start, end)
    orders = selected(doc, 'orders_daily', start, end)
    products = selected(doc, 'product_performance', start, end)
    customers = selected(doc, 'customers_daily', start, end)
    active = selected(doc, 'customer_activity', start, end)
    purchasing = defaultdict(int)
    for row in active:
        purchasing[row['customer_key']] += row['captured_orders']
    gross = sum(r['gross_cents'] for r in revenue)
    captured = sum(purchasing.values())
    return {'order_count': sum(r['order_count'] for r in orders),
        'paid_order_count': sum(r['order_count'] for r in orders if r['status'] in ('PAID', 'SHIPPED', 'DELIVERED')),
        'cancelled_order_count': sum(r['order_count'] for r in orders if r['status'] == 'CANCELLED'),
        'pending_order_count': sum(r['order_count'] for r in orders if r['status'] in ('PENDING', 'STOCK_RESERVED')),
        'gross_cents': gross, 'refunded_cents': sum(r['refunded_cents'] for r in revenue),
        'net_cents': sum(r['net_cents'] for r in revenue),
        'aov_cents': (2 * gross + captured) // (2 * captured) if captured else 0,
        'captured_order_count': captured,
        'registered_customers': sum(r['registered_customers'] for r in customers),
        'purchasing_customers': len(purchasing), 'repeat_customers': sum(n > 1 for n in purchasing.values()),
        'units_sold': sum(r['units_sold'] for r in products),
        'products': sorted(rollup(products, ['product_id', 'name', 'category'], ['units_sold', 'gross_cents', 'refunded_cents', 'net_cents']),
            key=lambda r: (-r['units_sold'], r['product_id'])),
        'categories': rollup(products, ['category'], ['units_sold', 'gross_cents', 'refunded_cents', 'net_cents']),
        'orders_by_status': rollup(orders, ['status'], ['order_count']),
        'revenue_daily': sorted(revenue, key=lambda r: r['date']),
        'orders_daily': sorted(rollup(orders, ['date'], ['order_count']), key=lambda r: r['date']),
        'customers_daily': sorted(customers, key=lambda r: r['date'])}
