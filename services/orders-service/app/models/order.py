"""Row shapes returned by psycopg (dict_row). The DDL lives in data/migrations/postgres."""
from datetime import datetime
from typing import TypedDict
from uuid import UUID


class OrderRow(TypedDict):
    order_id: int
    customer_id: int
    auth_user_id: int | None
    checkout_key: str | None
    status: str
    total_cents: int
    discount_cents: int
    shipping_cents: int
    currency: str
    created_at: datetime
    updated_at: datetime


class OrderItemRow(TypedDict):
    order_item_id: int
    order_id: int
    product_id: int
    quantity: int
    unit_price_cents: int
    sku: str | None
    product_name: str | None
    currency: str
    publication_version: int | None
    warehouse_id: int | None


class SagaRow(TypedDict):
    order_id: int
    step: str
    correlation_id: UUID
    payment_id: int | None
    cancel_requested: bool
    failure_code: str | None
    attempts: int
    next_attempt_at: datetime
    lease_owner: UUID | None
    lease_until: datetime | None
    simulation: str
    fault: str | None
    fault_consumed: bool
    reservation_ttl: int
    traceparent: str | None
    updated_at: datetime


class CheckoutRequestRow(TypedDict):
    user_id: int
    idempotency_key: str
    request_hash: str
    order_id: int
    created_at: datetime
