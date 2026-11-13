"""Public /api/payments endpoints."""
from fastapi import APIRouter, Header, Request, Response

from ..schemas.payment import Pay, Refund, public_payment
from ..security.dependencies import USER, require_staff
from ..services import charges, refunds

router = APIRouter()
REQUEST_KEY = Header(min_length=8, max_length=128)


@router.post('/api/payments')
def public_pay(body: Pay, request: Request, response: Response, user=USER):
    token = request.headers['Authorization'][7:]
    result = charges.customer_payment(body.order_id, body.amount_cents, token)
    if result is None:
        response.status_code = 202
        return {'order_id': body.order_id, 'status': 'PENDING_CHECKOUT'}
    return public_payment(result)


@router.get('/api/payments/{payment_id}')
def get_payment(payment_id: int, user=USER):
    return charges.visible(payment_id, user)


@router.post('/api/payments/{payment_id}/refund')
def public_refund(payment_id: int, body: Refund, idempotency_key: str = REQUEST_KEY, user=USER):
    require_staff(user)
    return refunds.refund_payment(payment_id, body.amount_cents, idempotency_key)
