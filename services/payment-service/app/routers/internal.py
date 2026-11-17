"""/internal endpoints called by the checkout Saga with a service token. Not in the public OpenAPI."""
from fastapi import APIRouter

from ..schemas.payment import InternalPay, InternalRefund, public_payment
from ..security.dependencies import RETURNS, TRUSTED
from ..services import charges, refunds

router = APIRouter()


@router.post('/internal/payments', dependencies=TRUSTED)
def internal_charge(body: InternalPay):
    return charges.charge(body)


@router.get('/internal/payments/order/{order_id}', dependencies=RETURNS)
def internal_get(order_id: int):
    row = charges.by_order(order_id)
    return {'payment': public_payment(row) if row else None}


@router.post('/internal/payments/{payment_id}/refund', dependencies=RETURNS)
def internal_refund(payment_id: int, body: InternalRefund):
    return refunds.refund_payment(payment_id, body.amount_cents, body.idempotency_key, saga_compensation=True)


@router.post('/internal/reconcile-refunds', dependencies=TRUSTED)
def reconcile_refunds():
    return refunds.reconcile()
