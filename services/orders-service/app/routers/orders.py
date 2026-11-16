"""Public /api/orders endpoints. The order total is always calculated by the server."""
from fastapi import APIRouter, Header, Response

from ..schemas.order import Checkout, Plan
from ..security.dependencies import USER, require_staff
from ..services import admission, checkout
from ..services.read_model import read_order

router = APIRouter()
REQUEST_KEY = Header(min_length=8, max_length=128)


@router.post('/api/orders/cart/validate')
def validate_cart(body: Checkout, user=USER):
    return checkout.validate_cart(body, user)


@router.post('/api/orders/testing/plans', status_code=201)
def test_plan(body: Plan, user=USER):
    require_staff(user)
    return checkout.configure_test_plan(body)


@router.post('/api/orders/{order_id}/testing/resume')
def test_resume(order_id: int, user=USER):
    require_staff(user)
    return checkout.resume_test(order_id, user)


@router.post('/api/orders', status_code=201)
def create_order(body: Checkout, response: Response, idempotency_key: str = REQUEST_KEY, user=USER):
    with admission.admitted():  # 429 CHECKOUT_QUEUE + Retry-After when every checkout slot is busy (step 6b)
        result, replayed = checkout.create(body, idempotency_key, user)
    if replayed:
        response.status_code = 200 if result['complete'] else 202
    elif not result['complete']:
        response.status_code = 202
    return result


@router.get('/api/orders')
def list_orders(page: int = 1, page_size: int = 20, all_customers: bool = False, user=USER):
    checkout.validate_page(page, page_size)
    if all_customers:
        require_staff(user)
    return checkout.page(page, page_size, None if all_customers else user['user_id'])


@router.get('/api/orders/{order_id}')
def get_order(order_id: int, user=USER):
    return read_order(order_id, user)


@router.get('/api/orders/{order_id}/status')
def get_status(order_id: int, user=USER):
    result = read_order(order_id, user)
    return {k: result[k] for k in ['order_id', 'status', 'complete', 'saga']}


@router.post('/api/orders/{order_id}/cancel')
def cancel(order_id: int, response: Response, user=USER):
    result = checkout.cancel(order_id, user)
    response.status_code = 200 if result['complete'] else 202
    return result
