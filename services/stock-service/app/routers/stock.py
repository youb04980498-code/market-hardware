"""Public /api/inventory endpoints. Customers read availability; staff manage stock and reservations."""
from uuid import UUID

from fastapi import APIRouter, Header

from ..exceptions.errors import unknown_operation
from ..schemas.stock import Adjustment, Reserve, Warehouse
from ..security.dependencies import USER, require_staff
from ..services import adjustments, reservations
from ..services import availability as stock_availability
from ..services import warehouses as warehouse_service

router = APIRouter()
UUID_KEY = Header()


@router.get('/api/inventory/availability/{product_id}')
@router.get('/api/inventory/products/{product_id}')
def availability(product_id: int, user=USER):
    return stock_availability.product(product_id)


@router.get('/api/inventory/products/{product_id}/warehouses')
def warehouses(product_id: int, user=USER):
    return stock_availability.product_warehouses(product_id)


@router.post('/api/inventory/warehouses', status_code=201)
def create_warehouse(body: Warehouse, user=USER):
    require_staff(user)
    return warehouse_service.create(body)


@router.post('/api/inventory/adjustments')
def adjust(body: Adjustment, idempotency_key: UUID = UUID_KEY, user=USER):
    require_staff(user)
    return adjustments.adjust(body, idempotency_key)


@router.post('/api/inventory/reservations')
def public_reserve(body: Reserve, user=USER):
    require_staff(user)
    return reservations.reserve(body)


@router.get('/api/inventory/reservations/{reservation_id}')
def get_reservation(reservation_id: int, user=USER):
    return reservations.visible(reservation_id, user)


@router.post('/api/inventory/reservations/{reservation_id}/{action}')
def public_transition(reservation_id: int, action: str, user=USER):
    require_staff(user)
    if action not in ('confirm', 'release'):
        unknown_operation()
    return reservations.staff_transition(reservation_id, action, user)


@router.post('/api/inventory/expire')
def public_expire(user=USER):
    require_staff(user)
    return reservations.expire()


@router.get('/api/inventory/warehouses')
def warehouse_summary(include_test: bool = False, user=USER):
    require_staff(user)
    return warehouse_service.summary(include_test)
