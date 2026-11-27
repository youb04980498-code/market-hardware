"""Request bodies of the Stock API (public and internal)."""
from pydantic import BaseModel, ConfigDict, Field


class Line(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, strict=True)
    warehouse_id: int = Field(gt=0, strict=True)
    quantity: int = Field(gt=0, le=10000, strict=True)


class Reserve(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order_id: int = Field(gt=0, strict=True)
    items: list[Line] = Field(min_length=1, max_length=50)
    ttl_seconds: int = Field(default=900, ge=1, le=86400)


class Warehouse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=100)
    city: str = Field(min_length=1, max_length=100)
    capacity_units: int = Field(ge=0, le=10000000, strict=True)
    classification: str = Field(default='OPERATIONAL', pattern='^(OPERATIONAL|TEST|ARCHIVED)$')


class Adjustment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, strict=True)
    warehouse_id: int = Field(gt=0, strict=True)
    delta: int = Field(ge=-100000, le=100000, strict=True)
    reason: str = Field(min_length=1, max_length=200)


class StockLookup(BaseModel):
    """Step 22: products whose operational stock the PC builder needs (at most the whole catalogue)."""
    model_config = ConfigDict(extra='forbid')
    product_ids: list[int] = Field(min_length=1, max_length=5000)


class AvailabilityRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[Line] = Field(min_length=1, max_length=50)


class ShipmentAdvance(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: str = Field(pattern='^(PICKING|PACKED|SHIPPED|IN_TRANSIT|OUT_FOR_DELIVERY|DELIVERED|DELIVERY_FAILED|RETURNED|CANCELLED)$')
    location: str | None = Field(default=None, max_length=120)
    detail: str | None = Field(default=None, max_length=200)


class ReturnLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, strict=True)
    quantity: int = Field(gt=0, le=100, strict=True)


class ReturnRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order_id: int = Field(gt=0, strict=True)
    reason: str = Field(min_length=3, max_length=500)
    items: list[ReturnLine] = Field(min_length=1, max_length=50)


class ReturnDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    approve: bool
    rejection_reason: str | None = Field(default=None, min_length=3, max_length=500)


class Disposition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(gt=0, strict=True)
    disposition: str = Field(pattern='^(RESTOCK|SCRAP)$')


class ReturnReception(BaseModel):
    model_config = ConfigDict(extra='forbid')
    lines: list[Disposition] = Field(min_length=1, max_length=50)
