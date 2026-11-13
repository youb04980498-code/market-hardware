"""Request bodies and the public payment representation."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SIMULATION = Literal['success', 'decline', 'timeout_once', 'timeout_succeeded', 'refund_fail_once']
PUBLIC_FIELDS = ['payment_id', 'order_id', 'amount_cents', 'currency', 'status', 'method', 'created_at', 'attempts']
REFUND_FIELDS = ['refund_id', 'payment_id', 'amount_cents', 'status', 'attempts']


class Pay(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order_id: int = Field(gt=0, strict=True)
    amount_cents: int | None = Field(default=None, ge=0, strict=True)


class InternalPay(Pay):
    simulation: SIMULATION = 'success'


class Refund(BaseModel):
    model_config = ConfigDict(extra='forbid')
    amount_cents: int = Field(gt=0, strict=True)


class InternalRefund(Refund):
    idempotency_key: str = Field(min_length=8, max_length=128)


def public_payment(row):
    return {k: row[k] for k in PUBLIC_FIELDS}
