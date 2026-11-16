"""Request bodies of the clickstream ingestion (step 8). Unknown fields are refused: no personal data gets in."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

EventType = Literal['product_view', 'cart_add', 'cart_remove', 'checkout_start', 'checkout_complete']


class ClickEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: UUID
    event_type: EventType
    session_id: UUID
    occurred_at: datetime
    product_id: int | None = Field(default=None, ge=1, le=2**53)
    quantity: int | None = Field(default=None, ge=1, le=100)
    unit_price_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    order_id: int | None = Field(default=None, ge=1, le=2**53)

    @model_validator(mode='after')
    def required_by_type(self):
        if self.event_type in ('product_view', 'cart_add', 'cart_remove') and self.product_id is None:
            raise ValueError('product_id is required for ' + self.event_type)
        if self.event_type in ('cart_add', 'cart_remove') and (self.quantity is None or self.unit_price_cents is None):
            raise ValueError('quantity and unit_price_cents are required for ' + self.event_type)
        if self.event_type == 'checkout_complete' and self.order_id is None:
            raise ValueError('order_id is required for checkout_complete')
        if self.occurred_at.tzinfo is None:
            raise ValueError('occurred_at must carry a time zone')
        return self


class ClickBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    events: list[ClickEvent] = Field(min_length=1, max_length=50)
