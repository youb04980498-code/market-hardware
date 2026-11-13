"""Staff-only operations: today's activity, operational alerts and server-side monitoring proxies."""
from uuid import UUID

from fastapi import APIRouter, Query

from market_analytics.serving import current

from ..security.staff import STAFF
from ..services import alerts as alert_service
from ..services import observability as monitoring
from ..services import reports

router = APIRouter()


@router.get('/api/analytics/operations/today')
def today(user=STAFF):
    doc, meta = current()
    return {**reports.today(doc), 'metadata': meta}


@router.get('/api/analytics/alerts')
def alerts(status: str | None = Query(None, pattern='^(ACTIVE|ACKNOWLEDGED|RESOLVED)$'),
           limit: int = Query(100, ge=1, le=500), user=STAFF):
    return alert_service.page(status, limit)


@router.get('/api/analytics/alerts/{alert_id}')
def detail(alert_id: UUID, user=STAFF):
    return alert_service.detail(alert_id)


@router.post('/api/analytics/alerts/{alert_id}/acknowledge')
def acknowledge(alert_id: UUID, user=STAFF):
    return alert_service.transition(alert_id, 'ACKNOWLEDGED', user)


@router.post('/api/analytics/alerts/{alert_id}/resolve')
def resolve(alert_id: UUID, user=STAFF):
    return alert_service.transition(alert_id, 'RESOLVED', user)


@router.get('/api/analytics/observability')
def observability(user=STAFF):
    return monitoring.current()


@router.get('/api/analytics/observability/history')
def metric_history(user=STAFF):
    return monitoring.history()


@router.get('/api/analytics/observability/traces')
def recent_traces(service: str = Query('orders', pattern='^(auth|orders|inventory|payments|catalog|analytics)$'), user=STAFF):
    return monitoring.recent_traces(service)
