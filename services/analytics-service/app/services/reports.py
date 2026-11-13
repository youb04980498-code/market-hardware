"""Business views over the committed release document. HTTP never runs Spark."""
from datetime import date

from market_analytics.model import quarter_bounds
from market_analytics.serving import current, report_for_period, rollup, selected

from ..core.config import low_stock_threshold
from ..exceptions.errors import fail, not_ready
from ..repositories import serving


def load():
    try:
        return current()
    except LookupError:
        not_ready()


def overview(doc, period):
    report = report_for_period(doc, period.start, period.end)
    return {k: v for k, v in report.items() if not isinstance(v, list)}


def revenue(doc, period, granularity):
    daily = selected(doc, 'revenue_daily', period.start, period.end)
    for row in daily:
        day = date.fromisoformat(row['date'])
        row['period'] = row['date'] if granularity == 'day' else row['date'][:7] if granularity == 'month' else f'{day.year}-Q{(day.month-1)//3+1}'
    return sorted(rollup(daily, ['period'], ['gross_cents', 'refunded_cents', 'net_cents']), key=lambda r: r['period'])


def orders(doc, period):
    report = report_for_period(doc, period.start, period.end)
    return {'daily': report['orders_daily'], 'statuses': report['orders_by_status']}


def products(doc, period, category, page, page_size):
    report = report_for_period(doc, period.start, period.end)
    data = [r for r in report['products'] if not category or r['category'] == category]
    return {'items': data[(page-1)*page_size:page*page_size], 'total': len(data), 'page': page,
        'page_size': page_size, 'categories': report['categories']}


def operational(doc, row, include_test):
    return include_test or doc.get('warehouse_classification', {}).get(str(row['warehouse_id']), 'OPERATIONAL') == 'OPERATIONAL'


def inventory(doc, warehouse_id, threshold, low_stock_only, include_test, page, page_size):
    limit = threshold if threshold is not None else low_stock_threshold()
    data = [r for r in doc['tables']['inventory_snapshot']
        if operational(doc, r, include_test)
        and (warehouse_id is None or r['warehouse_id'] == warehouse_id)
        and (not low_stock_only or r['available'] <= limit)]
    data.sort(key=lambda r: (r['available'], r['product_id'], r['warehouse_id']))
    return {'items': data[(page-1)*page_size:page*page_size], 'total': len(data), 'page': page,
        'page_size': page_size, 'threshold': limit,
        'warehouses': sorted({(r['warehouse_id'], r['warehouse']) for r in doc['tables']['inventory_snapshot']
            if operational(doc, r, include_test)})}


def customers(doc, period):
    report = report_for_period(doc, period.start, period.end)
    return {k: report[k] for k in ('registered_customers', 'purchasing_customers', 'repeat_customers', 'customers_daily')}


def quarter(year, quarter_number):
    try:
        quarter_bounds(year, quarter_number)
    except ValueError:
        fail(422, 'INVALID_QUARTER', 'Valid years 2000..2100 and quarters 1..4 are required')
    _, meta = load()
    result = serving.quarter(f'{year}-Q{quarter_number}')
    if not result:
        fail(404, 'QUARTER_NOT_MATERIALIZED', 'Run the quarterly batch script; HTTP does not execute Spark')
    return result['document'], meta


def today(doc):
    from datetime import UTC, datetime, timedelta
    start = datetime.now(UTC).date()
    report = report_for_period(doc, start.isoformat(), (start + timedelta(days=1)).isoformat())
    return {'data': {k: report[k] for k in ('order_count', 'gross_cents', 'net_cents', 'aov_cents')},
        'hourly': [r for r in doc['tables'].get('orders_hourly', []) if r['date'] == start.isoformat()],
        'low_stock_count': sum(r['available'] <= low_stock_threshold()
            for r in doc['tables']['inventory_snapshot'] if operational(doc, r, False))}
