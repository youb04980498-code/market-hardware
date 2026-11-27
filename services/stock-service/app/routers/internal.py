"""/internal endpoints called by Orders and the checkout Saga with a service token. Not in the public OpenAPI."""
from fastapi import APIRouter

from ..exceptions.errors import unknown_operation
from ..schemas.stock import AvailabilityRequest, Reserve, StockLookup
from ..security.dependencies import BUILDER, TRUSTED
from ..services import availability, reservations, shipments

router = APIRouter()


@router.post('/internal/availability', dependencies=TRUSTED)
def internal_availability(body: AvailabilityRequest):
    return availability.check(body.items)


@router.post('/internal/stock/operational', dependencies=BUILDER)
def internal_operational_stock(body: StockLookup):
    """Step 22 (ADR 0028): sellable units per product and operational warehouse, for the PC builder."""
    return availability.operational_stock(body.product_ids)


@router.post('/internal/reservations', dependencies=TRUSTED)
def internal_reserve(body: Reserve):
    return reservations.reserve(body)


@router.get('/internal/reservations/order/{order_id}', dependencies=TRUSTED)
def internal_reservations(order_id: int):
    return reservations.for_order(order_id)


@router.post('/internal/reservations/order/{order_id}/{action}', dependencies=TRUSTED)
def internal_transition(order_id: int, action: str):
    if action not in ('confirm', 'release'):
        unknown_operation()
    return reservations.transition(order_id, 'COMMITTED' if action == 'confirm' else 'RELEASED')


@router.post('/internal/expire', dependencies=TRUSTED)
def internal_expire():
    return reservations.expire()


@router.post('/internal/logistics/tick', dependencies=TRUSTED)
def internal_logistics_tick():
    """Simulated warehouse and carrier steps that are due, then pending order notifications."""
    return shipments.tick()
