"""Clickstream (step 8): public ingestion of storefront events; staff reads of the funnel and abandoned carts."""
from datetime import date

from fastapi import APIRouter, Header, Query

from ..schemas.clickstream import ClickBatch
from ..security.staff import STAFF
from ..services import clickstream

router = APIRouter()


@router.post('/api/analytics/events', status_code=202)
def ingest_events(body: ClickBatch, authorization: str | None = Header(default=None)):
    """Anonymous or signed-in shoppers. Best effort: answers 202 even when events had to be dropped."""
    return clickstream.ingest(body, authorization)


@router.get('/api/analytics/clickstream')
def clickstream_funnel(start: date | None = None, end: date | None = None,
                       limit: int = Query(20, ge=1, le=200), user=STAFF):
    """Staff: shopping funnel per day (history + live), abandonment rate and the latest abandoned carts."""
    return clickstream.funnel(start, end, limit)
