"""Step 17: the release document is parsed once per release, shared read-only, never for a health check."""
import copy
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from analytics_service.services import reports
from market_analytics import serving

DOCUMENT = {
    'release_id': 'r1', 'snapshot_at': '2026-11-20T08:00:00+00:00', 'revenue_basis': 'cohort',
    'classification_basis': 'current', 'warehouse_classification': {'1': 'OPERATIONAL'},
    'tables': {
        'revenue_daily': [{'date': '2026-11-19', 'gross_cents': 1000, 'refunded_cents': 100, 'net_cents': 900,
                           'payment_count': 2}],
        'orders_daily': [{'date': '2026-11-19', 'status': 'PAID', 'order_count': 2, 'ordered_cents': 1000}],
        'orders_hourly': [{'date': '2026-11-19', 'hour': 9, 'order_count': 2}],
        'product_performance': [{'date': '2026-11-19', 'product_id': 7, 'name': 'CPU', 'category': 'CPU',
                                 'units_sold': 2, 'gross_cents': 1000, 'refunded_cents': 100, 'net_cents': 900}],
        'customers_daily': [{'date': '2026-11-19', 'registered_customers': 1}],
        'customer_activity': [{'customer_key': 'k', 'date': '2026-11-19', 'captured_orders': 2}],
        'inventory_snapshot': [{'product_id': 7, 'warehouse_id': 1, 'warehouse': 'Lyon', 'available': 3}],
    }}


@pytest.fixture(autouse=True)
def empty_cache():
    serving._CACHE.update(release_id=None, document=None)
    serving._REPORTS.clear()
    yield
    serving._CACHE.update(release_id=None, document=None)
    serving._REPORTS.clear()


def test_document_is_parsed_once_per_release():
    calls = []

    def fetch(release_id):
        calls.append(release_id)
        return {'release_id': release_id}
    for _ in range(3):
        serving.document('r1', fetch)
    assert calls == ['r1']
    assert serving.document('r2', fetch)['release_id'] == 'r2'   # a new release replaces the former one
    assert calls == ['r1', 'r2']


def test_concurrent_requests_parse_the_document_once():
    calls, started = [], threading.Barrier(8)

    def fetch(release_id):
        calls.append(release_id)
        return {'release_id': release_id}

    def request():
        started.wait()
        serving.document('r1', fetch)
    threads = [threading.Thread(target=request) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == ['r1']


def test_missing_release_document_is_not_ready():
    with pytest.raises(LookupError, match='ANALYTICS_NOT_READY'):
        serving.document('gone', lambda release_id: None)
    assert serving._CACHE['release_id'] is None


def test_health_never_parses_the_document(monkeypatch):
    pipeline = {'last_success_at': datetime.now(UTC), 'error_code': None, 'state': 'RUNNING'}
    monkeypatch.setattr(serving, 'status', lambda: ({'release_id': 'r1', 'published_at': None}, pipeline))
    monkeypatch.setattr(serving, 'fetch_document', lambda release_id: pytest.fail('health parsed the document'))
    assert serving.health() == {'release_id': 'r1', 'stale': False}


def test_reports_never_modify_the_shared_document():
    document, original = DOCUMENT, copy.deepcopy(DOCUMENT)
    period = SimpleNamespace(start=None, end=None)
    for granularity in ('day', 'month', 'quarter'):
        assert reports.revenue(document, period, granularity)[0]['net_cents'] == 900
    reports.overview(document, period)
    reports.orders(document, period)
    reports.products(document, period, None, 1, 20)
    reports.customers(document, period)
    reports.inventory(document, None, 5, False, False, 1, 20)
    reports.today(document)
    for _ in range(2):  # the cached reports are shared too: reading them twice changes nothing
        reports.products(document, period, 'CPU', 1, 1)
        reports.customers(document, period)
    assert document == original


def test_a_period_report_is_computed_once_per_release(monkeypatch):
    calls = []
    real = serving.report_for_period

    def counting(doc, start=None, end=None):
        calls.append((doc['release_id'], start, end))
        return real(doc, start, end)
    monkeypatch.setattr(serving, 'report_for_period', counting)
    serving._REPORTS.clear()
    period = SimpleNamespace(start=None, end=None)
    for _ in range(3):
        reports.overview(DOCUMENT, period)
        reports.customers(DOCUMENT, period)
    assert calls == [('r1', None, None)]
    reports.overview(DOCUMENT, SimpleNamespace(start='2026-11-01', end='2026-12-01'))
    assert len(calls) == 2
    # A new release empties the report cache with the former document.
    serving._CACHE.update(release_id='r1', document=DOCUMENT)
    serving.document('r2', lambda release_id: {**DOCUMENT, 'release_id': 'r2'})
    assert serving._REPORTS == {}


def test_report_cache_is_bounded(monkeypatch):
    serving._REPORTS.clear()
    monkeypatch.setattr(serving, 'REPORT_CACHE_SIZE', 3)
    for day in range(1, 6):
        serving.cached_report(DOCUMENT, f'2026-11-0{day}', None)
    assert len(serving._REPORTS) == 3
    assert ('r1', '2026-11-05', None) in serving._REPORTS and ('r1', '2026-11-01', None) not in serving._REPORTS


def test_today_reads_the_low_stock_threshold_once(monkeypatch):
    calls = []
    monkeypatch.setattr(reports, 'low_stock_threshold', lambda: calls.append(1) or 5)
    many = {**DOCUMENT, 'tables': {**DOCUMENT['tables'], 'inventory_snapshot': DOCUMENT['tables']['inventory_snapshot'] * 500}}
    assert reports.today(many)['low_stock_count'] == 500
    assert len(calls) == 1
