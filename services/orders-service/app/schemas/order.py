"""Request bodies of the Orders API. Prices never come from the client."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Item(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, le=2**63-1, strict=True)
    quantity: int = Field(gt=0, le=10000, strict=True)
    # Accepted as a client hint solely to demonstrate that it never sets the purchase price.
    unit_price_cents: int | None = Field(default=None, ge=0, strict=True)


PROMO_PATTERN = r'^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$'
CATEGORY_PATTERN = r'^[A-Z_]{2,32}$'


class Checkout(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[Item] = Field(min_length=1, max_length=50)
    warehouse_id: int = Field(default=1, gt=0, strict=True)
    # Only the code is accepted; the discount is always recalculated by the server.
    promo_code: str | None = Field(default=None, pattern=PROMO_PATTERN)


class PromoTargets(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_ids: list[int] = Field(default_factory=list, max_length=500)
    categories: list[str] = Field(default_factory=list, max_length=20)


class PromoCode(BaseModel):
    """Staff-defined promotion. Percent values are 1-100; amounts are in cents; FREE_SHIPPING has value 0."""
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=PROMO_PATTERN)
    description: str = Field(default='', max_length=200)
    kind: Literal['PERCENT', 'AMOUNT', 'FREE_SHIPPING']
    value: int = Field(default=0, ge=0, le=100_000_000, strict=True)
    starts_at: datetime
    ends_at: datetime
    min_subtotal_cents: int = Field(default=0, ge=0, le=100_000_000, strict=True)
    max_uses: int | None = Field(default=None, gt=0, le=10_000_000, strict=True)
    once_per_customer: bool = True
    targets: PromoTargets = Field(default_factory=PromoTargets)


class Plan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)
    simulation: Literal['success', 'decline', 'timeout_once', 'timeout_succeeded', 'refund_fail_once'] = 'success'
    fault: Literal['pause_after_reserve', 'crash_after_reserve', 'crash_after_payment', 'crash_after_finalize',
                   'finalize_fail_once', 'finalize_permanent', 'compensation_fail_once'] | None = None
    reservation_ttl: int = Field(default=900, ge=1, le=900)


class PurchaseLimit(BaseModel):
    """Staff-defined cap on the units of one product a customer may buy during an offer."""
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, le=2**63-1, strict=True)
    max_quantity: int = Field(gt=0, le=10000, strict=True)
    starts_at: datetime
    ends_at: datetime
    reason: str = Field(default='', max_length=200)


class Fulfilment(BaseModel):
    """Logistics progress reported by the Stock service (step 5)."""
    model_config = ConfigDict(extra='forbid')
    status: Literal['SHIPPED', 'DELIVERED']
