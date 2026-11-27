"""/internal endpoints called by Stock and Payment with a service token. Not in the public OpenAPI."""
from fastapi import APIRouter

from ..schemas.order import Fulfilment
from ..security.dependencies import trusted
from ..services import checkout, fulfilment
from ..services.read_model import read_contact, read_order

router = APIRouter()


@router.get('/internal/orders/{order_id}', dependencies=trusted('inventory', 'payments'))
def internal_order(order_id: int):
    return read_order(order_id, internal_view=True)


@router.get('/internal/orders/{order_id}/contact', dependencies=trusted('payments'))
def internal_contact(order_id: int):
    """Step 21: where Payments sends the confirmation e-mail. The address never travels in a Kafka event."""
    return read_contact(order_id)


@router.post('/internal/orders/{order_id}/resume', dependencies=trusted('payments'))
def internal_resume(order_id: int):
    return checkout.resume(order_id)


@router.post('/internal/orders/{order_id}/expire', dependencies=trusted('inventory'))
def expire_context(order_id: int):
    return checkout.expiry_decision(order_id)


@router.post('/internal/orders/{order_id}/refund-status', dependencies=trusted('payments'))
def refund_status(order_id: int):
    return checkout.reconcile_refund(order_id)


@router.post('/internal/orders/{order_id}/fulfilment', dependencies=trusted('inventory'))
def fulfilment_progress(order_id: int, body: Fulfilment):
    return fulfilment.record(order_id, body.status)
