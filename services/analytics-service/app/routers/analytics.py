"""Staff-only /api/analytics reports over the current committed release."""
from typing import Literal

from fastapi import APIRouter, Depends, Query

from ..exceptions.errors import fail
from ..repositories import serving
from ..schemas.analytics import (
    CATEGORIES,
    AnalyticsResponse,
    Overview,
    Period,
    Revenue,
    response,
)
from ..security.staff import STAFF
from ..services import reports
from ..services.reports import load

router = APIRouter()
PERIOD = Depends(Period)


@router.get('/health')
@router.get('/api/analytics/health')
def health():
    meta = reports.health()  # step 17: the release pointer only, never the document
    return {'status': 'degraded' if meta['stale'] else 'ok', 'service': 'analytics', 'release_id': meta['release_id']}


@router.get('/api/analytics/overview', response_model=AnalyticsResponse[Overview])
def overview(period=PERIOD, user=STAFF):
    doc, meta = load()
    return response(reports.overview(doc, period), meta)


@router.get('/api/analytics/revenue', response_model=AnalyticsResponse[list[Revenue]])
def revenue(period=PERIOD, granularity: Literal['day', 'month', 'quarter'] = 'day', user=STAFF):
    doc, meta = load()
    return response(reports.revenue(doc, period, granularity), meta)


@router.get('/api/analytics/orders', response_model=AnalyticsResponse)
def orders(period=PERIOD, user=STAFF):
    doc, meta = load()
    return response(reports.orders(doc, period), meta)


@router.get('/api/analytics/products/top', response_model=AnalyticsResponse)
def products(period=PERIOD, category: str | None = None, page: int = Query(1, ge=1, le=10000),
             page_size: int = Query(20, ge=1, le=100), user=STAFF):
    if category and category not in CATEGORIES:
        fail(422, 'INVALID_CATEGORY', 'Unknown product category')
    doc, meta = load()
    return response(reports.products(doc, period, category, page, page_size), meta)


@router.get('/api/analytics/inventory', response_model=AnalyticsResponse)
def inventory(warehouse_id: int | None = Query(None, gt=0), threshold: int | None = Query(None, ge=0, le=100000),
              low_stock_only: bool = False, include_test: bool = False, page: int = Query(1, ge=1, le=10000),
              page_size: int = Query(20, ge=1, le=100), user=STAFF):
    doc, meta = load()
    return response(reports.inventory(doc, warehouse_id, threshold, low_stock_only, include_test, page, page_size), meta)


@router.get('/api/analytics/customers', response_model=AnalyticsResponse)
def customers(period=PERIOD, user=STAFF):
    doc, meta = load()
    return response(reports.customers(doc, period), meta)


@router.get('/api/analytics/quarters', response_model=AnalyticsResponse)
def quarters(user=STAFF):
    _, meta = load()
    return response(serving.quarterly_latest(), meta)


@router.get('/api/analytics/quarters/{year}/{quarter}', response_model=AnalyticsResponse)
def quarter(year: int, quarter: int, user=STAFF):
    document, meta = reports.quarter(year, quarter)
    return response(document, meta)


@router.get('/api/analytics/pipeline/status', response_model=AnalyticsResponse)
def pipeline(user=STAFF):
    doc, meta = load()
    return response({'pipeline': serving.pipeline_status(), 'reconciliation': doc['reconciliation']}, meta)
