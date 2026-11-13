"""Request bodies of the Orders API. Prices never come from the client."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Item(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, le=2**63-1, strict=True)
    quantity: int = Field(gt=0, le=10000, strict=True)
    # Accepted as a client hint solely to demonstrate that it never sets the purchase price.
    unit_price_cents: int | None = Field(default=None, ge=0, strict=True)


class Checkout(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[Item] = Field(min_length=1, max_length=50)
    warehouse_id: int = Field(default=1, gt=0, strict=True)


class Plan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)
    simulation: Literal['success', 'decline', 'timeout_once', 'timeout_succeeded', 'refund_fail_once'] = 'success'
    fault: Literal['pause_after_reserve', 'crash_after_reserve', 'crash_after_payment', 'crash_after_finalize',
                   'finalize_fail_once', 'finalize_permanent', 'compensation_fail_once'] | None = None
    reservation_ttl: int = Field(default=900, ge=1, le=900)
