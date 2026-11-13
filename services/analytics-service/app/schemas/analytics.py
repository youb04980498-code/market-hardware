"""Response models, the date-range query dependency and the published metric definitions."""
from datetime import date, datetime
from typing import Annotated, Generic, Literal, TypeVar

from fastapi import Query
from pydantic import BaseModel, Field

from ..exceptions.errors import fail


class Freshness(BaseModel):
    release_id: str
    snapshot_at: datetime
    last_refresh_at: datetime | None
    published_at: datetime
    freshness_seconds: float | None
    stale: bool
    pipeline_state: str
    error_code: str | None
    currency: Literal['EUR']
    timezone: Literal['UTC']
    revenue_basis: str
    classification_basis: str


class Overview(BaseModel):
    order_count: int
    paid_order_count: int
    cancelled_order_count: int
    pending_order_count: int
    gross_cents: int
    refunded_cents: int
    net_cents: int
    aov_cents: int
    captured_order_count: int
    registered_customers: int
    purchasing_customers: int
    repeat_customers: int
    units_sold: int


class Revenue(BaseModel):
    period: str
    gross_cents: int
    refunded_cents: int
    net_cents: int


Data = TypeVar('Data')


class AnalyticsResponse(BaseModel, Generic[Data]):
    data: Data
    metadata: Freshness
    definitions: dict[str, str] = Field(default_factory=dict)


class Period:
    def __init__(self, start: Annotated[date | None, Query(alias='from')] = None,
                 end: Annotated[date | None, Query(alias='to')] = None):
        if start and end and start >= end:
            fail(422, 'INVALID_DATE_RANGE', 'from must precede exclusive to')
        self.start = start.isoformat() if start else None
        self.end = end.isoformat() if end else None


CATEGORIES = ('CPU', 'MOTHERBOARD', 'RAM', 'GPU', 'SSD', 'PSU', 'CASE', 'COOLER', 'PERIPHERAL', 'UNKNOWN')
DEFINITIONS = {
    'revenue': 'Captured payments only; payment-creation UTC cohorts with latest successful refunds. Historical REFUNDED without refund rows means full refund, occurrence date unknown.',
    'aov': 'Gross captured cents / distinct captured orders, rounded half up to integer cents; includes later-refunded orders.',
    'customers': 'Orders customer registry, including synthetic historical customers; not all Auth identities.',
    'products': 'Gross sold units, no inferred physical returns; frozen line prices. Current published category classification or UNKNOWN.',
    'freshness': 'Eventual consistency. Last refresh is a successful authoritative snapshot verification. Readiness is not financial reconciliation.',
}


def response(data, meta):
    return {'data': data, 'metadata': meta, 'definitions': DEFINITIONS}
