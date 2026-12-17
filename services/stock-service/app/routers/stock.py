"""Public /api/inventory endpoints. Customers read availability; staff manage stock and reservations."""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Header, Query

from ..exceptions.errors import unknown_operation
from ..schemas.stock import (
    Adjustment,
    Reserve,
    ReturnDecision,
    ReturnReception,
    ReturnRequest,
    ShipmentAdvance,
    Warehouse,
)
from ..security.dependencies import USER, require_staff
from ..services import adjustments, logistics, reservations, returns, shipments
from ..services import availability as stock_availability
from ..services import warehouses as warehouse_service

router = APIRouter()


def _staff(user):
    """Customers see OPERATIONAL warehouses only; staff tools (demo and benchmark scripts) also read TEST ones."""
    return bool(set(user.get('roles', [])) & {'staff', 'operator', 'admin'})
UUID_KEY = Header()


@router.get('/api/inventory/availability/{product_id}')
@router.get('/api/inventory/products/{product_id}')
def availability(product_id: int, user=USER):
    return stock_availability.product(product_id, operational_only=not _staff(user))


@router.get('/api/inventory/products/{product_id}/warehouses')
def warehouses(product_id: int, user=USER):
    return stock_availability.product_warehouses(product_id, operational_only=not _staff(user))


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


@router.get('/api/inventory/shipments')
def shipment_list(status: str | None = Query(default=None, pattern='^[A-Z_]{4,20}$'), warehouse_id: int | None = Query(default=None, gt=0),
                  before_id: int | None = Query(default=None, gt=0), limit: int = Query(default=50, ge=1, le=200),
                  include_test: bool = True, user=USER):
    require_staff(user)
    return shipments.listing(status, warehouse_id, before_id, limit, include_test)


@router.get('/api/inventory/shipments/order/{order_id}')
def order_tracking(order_id: int, user=USER):
    return shipments.for_order(order_id, user)


@router.get('/api/inventory/shipments/{shipment_id}')
def shipment_detail(shipment_id: int, user=USER):
    require_staff(user)
    return shipments.detail(shipment_id)


@router.post('/api/inventory/shipments/{shipment_id}/advance')
def shipment_advance(shipment_id: int, body: ShipmentAdvance, user=USER):
    require_staff(user)
    return shipments.advance(shipment_id, body)


@router.post('/api/inventory/shipments/{shipment_id}/pick')
def shipment_pick(shipment_id: int, product_id: int | None = Query(default=None, gt=0), user=USER):
    require_staff(user)
    return shipments.pick(shipment_id, product_id)


@router.get('/api/inventory/logistics/overview')
def logistics_overview(start: date | None = None, end: date | None = None, include_test: bool = False, user=USER):
    """Staff dashboard: parcels in progress, alerts, and indicators over [start, end) (UTC days)."""
    require_staff(user)
    return logistics.overview(start, end, include_test)


@router.get('/api/inventory/logistics/alerts')
def logistics_alerts(limit: int = Query(default=100, ge=1, le=500), include_test: bool = False, user=USER):
    require_staff(user)
    return logistics.alerts(limit, include_test)


@router.post('/api/inventory/returns', status_code=201)
def request_return(body: ReturnRequest, user=USER):
    """Customer: return lines of a delivered order (14 days). One return per parcel concerned."""
    return returns.create(body, user)


@router.get('/api/inventory/returns/order/{order_id}')
def order_returns(order_id: int, user=USER):
    return returns.for_order(order_id, user)


@router.get('/api/inventory/returns')
def return_list(status: str | None = Query(default=None, pattern='^(REQUESTED|APPROVED|REJECTED|RECEIVED|REFUNDED)$'),
                limit: int = Query(default=50, ge=1, le=200), user=USER):
    require_staff(user)
    return returns.listing(status, limit)


@router.post('/api/inventory/returns/{return_id}/decision')
def decide_return(return_id: int, body: ReturnDecision, user=USER):
    return returns.decide(return_id, body, user)


@router.post('/api/inventory/returns/{return_id}/reception')
def receive_return(return_id: int, body: ReturnReception, user=USER):
    return returns.receive(return_id, body, user)


@router.post('/api/inventory/returns/{return_id}/refund')
def refund_return(return_id: int, user=USER):
    return returns.refund(return_id, user)
