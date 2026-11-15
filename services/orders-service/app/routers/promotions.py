"""Staff administration of promotion codes and purchase limits. Customers only submit a code at checkout."""
from fastapi import APIRouter, Path

from ..schemas.order import PROMO_PATTERN, PromoCode, PurchaseLimit
from ..security.dependencies import USER, require_staff
from ..services import limits, promotions

router = APIRouter()
CODE = Path(pattern=PROMO_PATTERN)


@router.get('/api/orders/promo-codes')
def list_codes(user=USER):
    require_staff(user)
    return {'items': promotions.listing()}


@router.post('/api/orders/promo-codes', status_code=201)
def create_code(body: PromoCode, user=USER):
    require_staff(user)
    return promotions.create(body)


@router.post('/api/orders/promo-codes/{code}/deactivate')
def deactivate_code(code: str = CODE, user=USER):
    require_staff(user)
    return promotions.deactivate(code)


@router.get('/api/orders/purchase-limits')
def list_limits(user=USER):
    require_staff(user)
    return limits.listing()


@router.post('/api/orders/purchase-limits', status_code=201)
def create_limit(body: PurchaseLimit, user=USER):
    require_staff(user)
    return limits.create(body)


@router.post('/api/orders/purchase-limits/{limit_id}/deactivate')
def deactivate_limit(limit_id: int, user=USER):
    require_staff(user)
    return limits.deactivate(limit_id)
