"""Public /api/payments endpoints."""
from fastapi import APIRouter, Header, Request, Response

from ..schemas.payment import Pay, Refund, public_payment
from ..security.dependencies import USER, require_staff
from ..services import charges, invoicing, refunds

router = APIRouter()
REQUEST_KEY = Header(min_length=8, max_length=128)
PDF = {200: {'content': {'application/pdf': {}}, 'description': 'Invoice document'}}


@router.get('/api/payments/orders/{order_id}/invoice')
def order_invoice(order_id: int, user=USER):
    """The order's invoice for its customer (owner of the payment) or the staff; generated after payment."""
    return invoicing.for_order(order_id, user)


@router.get('/api/payments/invoices/{invoice_id}/pdf', response_class=Response, responses=PDF)
def invoice_pdf(invoice_id: int, user=USER):
    row, data = invoicing.document(invoice_id, user)
    return Response(data, media_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="{row["invoice_number"]}.pdf"',
        'Cache-Control': 'private, no-store'})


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
