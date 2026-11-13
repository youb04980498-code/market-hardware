"""Row shapes returned by psycopg (dict_row). The DDL lives in data/migrations/postgres."""
from datetime import datetime
from typing import TypedDict
from uuid import UUID


class WarehouseRow(TypedDict):
    warehouse_id: int
    name: str
    city: str
    capacity_units: int
    classification: str


class StockRow(TypedDict):
    product_id: int
    warehouse_id: int
    quantity: int
    reserved_quantity: int
    updated_at: datetime


class ReservationRow(TypedDict):
    reservation_id: int
    order_id: int
    product_id: int
    warehouse_id: int
    quantity: int
    status: str
    created_at: datetime
    expires_at: datetime | None


class AdjustmentRow(TypedDict):
    adjustment_id: UUID
    request_hash: str
    product_id: int
    warehouse_id: int
    delta: int
    reason: str
    created_at: datetime
