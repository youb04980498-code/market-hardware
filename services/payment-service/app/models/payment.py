"""Row shapes returned by psycopg (dict_row). The DDL lives in data/migrations/postgres."""
from datetime import datetime
from typing import TypedDict


class PaymentRow(TypedDict):
    payment_id: int
    order_id: int
    amount_cents: int
    currency: str
    status: str
    method: str
    idempotency_key: str
    owner_user_id: int | None
    simulation: str
    attempts: int
    created_at: datetime


class RefundRow(TypedDict):
    refund_id: int
    payment_id: int
    idempotency_key: str
    amount_cents: int
    request_hash: str
    status: str
    attempts: int
    notify_pending: bool
    created_at: datetime
