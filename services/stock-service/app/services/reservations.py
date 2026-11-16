"""Checkout reservations.

Overselling is impossible because inventory.create_reservation moves reserved_quantity with a conditional
UPDATE on the stock row (quantity - reserved_quantity >= n). Stock rows are locked in (warehouse, product)
order to avoid deadlocks. The warehouse row is NOT locked here: reserving, confirming or releasing never
increases the warehouse load, so only restocking (adjustments) serializes on it (step 4, see ADR 0013).
"""
from datetime import timedelta

from market_common.common import now, require_staff

from ..clients import orders
from ..core import cache
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import reservations
from . import shipments


def reserve(body):
    context = orders.order_context(body.order_id)
    expected = {(i['product_id'], i['warehouse_id']): i['quantity'] for i in context['items']}
    actual = {(i.product_id, i.warehouse_id): i.quantity for i in body.items}
    if len(actual) != len(body.items) or expected != actual:
        fail(409, 'ORDER_MISMATCH', 'Reservation must match the authenticated checkout lines')
    result = []
    pairs = [(i.product_id, i.warehouse_id) for i in body.items]
    try:
        with transaction(f'order:{body.order_id}:reserve') as conn:
            reservations.order_lock(conn, body.order_id)
            for line in sorted(body.items, key=lambda i: (i.warehouse_id, i.product_id)):
                existing = reservations.find_line(conn, body.order_id, line.product_id, line.warehouse_id)
                if existing is None and context['status'] not in ('PENDING', 'STOCK_RESERVED'):
                    fail(409, 'ORDER_TERMINAL', 'Order cannot acquire new reservations')
                row = reservations.create(conn, body.order_id, line.product_id, line.warehouse_id, line.quantity)
                if row['status'] == 'RELEASED':
                    fail(409, 'RESERVATION_EXPIRED', 'Reservation is no longer active')
                if row['expires_at'] is None and existing is None:
                    row = reservations.set_expiry(conn, row['reservation_id'], now() + timedelta(seconds=body.ttl_seconds))
                result.append(row)
            cache.publish(conn, pairs)
    except Exception:
        cache.forget(pairs)
        raise
    return {'reservations': result}


def transition(order_id, target, reservation_id=None):
    pairs = []
    try:
        with transaction(f'order:{order_id}:{target}') as conn:
            reservations.order_lock(conn, order_id)
            rows = reservations.lock_order(conn, order_id)
            selected = [r for r in rows if reservation_id is None or r['reservation_id'] == reservation_id]
            pairs = [(r['product_id'], r['warehouse_id']) for r in selected]
            if target == 'COMMITTED' and (not selected or any(r['status'] == 'RELEASED' for r in selected)):
                fail(409, 'RESERVATION_NOT_ACTIVE', 'Cannot finalize a released or missing reservation')
            for row in selected:
                if row['status'] == 'ACTIVE':
                    reservations.set_status(conn, row['reservation_id'], target)
                elif row['status'] != target and reservation_id is not None:
                    fail(409, 'RESERVATION_TERMINAL', 'Reservation is already finalized')
            if target == 'COMMITTED':
                # Paid reservations open the parcel in the same transaction (step 5): no order ships unpaid.
                shipments.open_for_order(conn, order_id)
            cache.publish(conn, pairs)
            return {'reservations': reservations.for_order(conn, order_id)}
    except Exception:
        cache.forget(pairs)
        raise


def expire():
    with transaction() as conn:
        rows = reservations.expired_active(conn)
    released = 0
    for row in rows:
        decision = orders.expiry_decision(row['order_id'])
        if decision['safe_to_release']:
            pair = [(row['product_id'], row['warehouse_id'])]
            try:
                with transaction(f"reservation:{row['reservation_id']}:expire") as conn:
                    released += reservations.release_if_expired(conn, row['reservation_id'])
                    cache.publish(conn, pair)
            except Exception:
                cache.forget(pair)
                raise
    return {'released': released}


def for_order(order_id):
    with transaction() as conn:
        return {'reservations': reservations.for_order(conn, order_id)}


def visible(reservation_id, user):
    with transaction() as conn:
        row = reservations.by_id(conn, reservation_id)
    if row is None:
        fail(404, 'NOT_FOUND', 'Reservation not found')
    # Inventory does not read Orders tables: ownership is checked through the Orders API.
    context = orders.order_context(row['order_id'])
    if context['auth_user_id'] != user['user_id']:
        require_staff(user)
    return row


def staff_transition(reservation_id, action, user):
    row = visible(reservation_id, user)
    context = orders.order_context(row['order_id'])
    allowed = context['status'] == 'PAID' if action == 'confirm' else context['status'] in ('CANCELLED', 'PAYMENT_FAILED', 'REFUNDED')
    if not allowed:
        fail(409, 'CHECKOUT_OWNS_RESERVATION', 'Active checkout reservations are controlled by the Saga')
    return transition(row['order_id'], 'COMMITTED' if action == 'confirm' else 'RELEASED', reservation_id)
