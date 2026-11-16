"""Logistics from payment to delivery (step 5, ADR 0014).

A parcel is opened in the transaction that commits the paid reservations (FINALIZE step of the checkout
Saga), so an unpaid order never ships. Its status then moves through the state machine of migration 018:

    PENDING -> PICKING -> PACKED -> SHIPPED -> IN_TRANSIT -> OUT_FOR_DELIVERY -> DELIVERED
                                                   \\-> DELIVERY_FAILED -> OUT_FOR_DELIVERY (2nd attempt) | RETURNED

Staff move parcels by hand; with LOGISTICS_SIMULATION=1 a simulated warehouse and carrier also move them
on a schedule (tick, called by the checkout-saga maintenance loop), with delays and failed deliveries.
Every change is tracked and published by the database. The order status (SHIPPED, DELIVERED) is pushed to
Orders through its internal API and retried until acknowledged: inventory never writes the orders schema.
"""
import logging
import random
import time
from datetime import timedelta

import psycopg

from market_common.common import RemoteError, now, require_staff, roles

from ..clients import orders
from ..core.config import (
    default_carrier,
    logistics_simulation_enabled,
    logistics_step_seconds,
)
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import shipments as repo

LOG = logging.getLogger('logistics')
NEXT = {'PENDING': 'PICKING', 'PICKING': 'PACKED', 'PACKED': 'SHIPPED', 'SHIPPED': 'IN_TRANSIT',
        'IN_TRANSIT': 'OUT_FOR_DELIVERY'}
TERMINAL = {'DELIVERED', 'RETURNED', 'CANCELLED'}
MAX_DELIVERY_ATTEMPTS = 2
HUBS = ['Plateforme de tri de Paris-Nord', 'Plateforme de tri de Lyon', 'Plateforme de tri de Bordeaux',
        'Plateforme de tri de Lille', 'Plateforme de tri de Strasbourg']
PUBLIC_FIELDS = ['shipment_id', 'order_id', 'warehouse_id', 'warehouse_name', 'warehouse_city', 'carrier_code',
                 'carrier_name', 'service_level', 'status', 'tracking_number', 'promised_at', 'created_at',
                 'updated_at', 'packed_at', 'shipped_at', 'delivered_at', 'delivery_attempts']


def steps_before_next(status, transit_days):
    """Mean number of simulated steps before the parcel leaves `status` (None: nothing scheduled)."""
    if status in TERMINAL:
        return None
    return {'IN_TRANSIT': transit_days, 'DELIVERY_FAILED': 2}.get(status, 1)


def due_after(status, parcel, rng):
    steps = steps_before_next(status, parcel['transit_days'])
    if steps is None or not logistics_simulation_enabled():
        return None
    return now() + timedelta(seconds=logistics_step_seconds() * steps * rng.uniform(0.5, 1.5))


def simulate(parcel):
    """Next status chosen by the simulated warehouse or carrier. Deterministic for a given parcel state."""
    rng = random.Random(f"{parcel['shipment_id']}:{parcel['status']}:{parcel['delivery_attempts']}")
    status, depot = parcel['status'], 'Entrepôt ' + parcel['warehouse_name']
    if status == 'OUT_FOR_DELIVERY':
        if rng.random() < float(parcel['failure_rate']):
            return 'DELIVERY_FAILED', 'Adresse de livraison', 'Destinataire absent, avis de passage déposé', rng
        return 'DELIVERED', 'Adresse de livraison', 'Colis remis au destinataire', rng
    if status == 'DELIVERY_FAILED':
        if parcel['delivery_attempts'] < MAX_DELIVERY_ATTEMPTS:
            return 'OUT_FOR_DELIVERY', 'Agence de livraison locale', 'Nouvelle tentative de livraison', rng
        return 'RETURNED', depot, "Retour à l'entrepôt après échec de livraison", rng
    target = NEXT[status]
    location, detail = {
        'PICKING': (depot, 'Préparation de la commande'),
        'PACKED': (depot, 'Colis emballé'),
        'SHIPPED': (depot, 'Colis remis au transporteur'),
        'IN_TRANSIT': (rng.choice(HUBS), 'En cours d’acheminement'),
        'OUT_FOR_DELIVERY': ('Agence de livraison locale', 'En cours de livraison'),
    }[target]
    return target, location, detail, rng


def tracking_number(parcel):
    return f"MH{parcel['service_level'][0]}{parcel['shipment_id']:010d}"


def open_for_order(conn, order_id):
    """Called in the transaction that commits the order's paid reservations."""
    rng = random.Random(f'open:{order_id}')
    first_step = now() + timedelta(seconds=logistics_step_seconds() * rng.uniform(0.5, 1.5)) \
        if logistics_simulation_enabled() else None
    return repo.open_for_order(conn, order_id, default_carrier(), first_step)


def _move(conn, parcel, target, location, detail, rng, auto_pick):
    repo.track(conn, location, detail)
    if target == 'PACKED' and auto_pick:
        repo.pick(conn, parcel['shipment_id'])
    return repo.move(conn, parcel['shipment_id'], target, due_after(target, parcel, rng),
                     tracking_number(parcel) if target == 'SHIPPED' else None)


def _rule_violation(exc):
    message = (exc.diag.message_primary or '') if exc.diag else ''
    if 'Invalid shipment transition' in message:
        fail(409, 'INVALID_SHIPMENT_TRANSITION', message)
    if 'picked' in message:
        fail(409, 'PICKING_INCOMPLETE', message)
    fail(409, 'SHIPMENT_RULE_VIOLATION', message or 'Shipment rule violated')


def advance(shipment_id, body):
    """Staff action: move a parcel to the requested status (the database refuses illegal transitions)."""
    try:
        with transaction(f'shipment:{shipment_id}:{body.status}') as conn:
            parcel = repo.lock(conn, shipment_id)
            if parcel is None:
                fail(404, 'NOT_FOUND', 'Shipment not found')
            rng = random.Random(f"{shipment_id}:{parcel['status']}:{parcel['delivery_attempts']}:staff")
            moved = _move(conn, parcel, body.status, body.location or 'Entrepôt ' + parcel['warehouse_name'],
                          body.detail or '', rng, auto_pick=False)
    except psycopg.errors.CheckViolation as exc:
        _rule_violation(exc)
    if moved['order_sync']:
        sync_pending(deadline=time.monotonic() + 3, shipment_id=shipment_id)
    return detail(shipment_id)


def pick(shipment_id, product_id=None):
    try:
        with transaction(f'shipment:{shipment_id}:pick') as conn:
            parcel = repo.lock(conn, shipment_id)
            if parcel is None:
                fail(404, 'NOT_FOUND', 'Shipment not found')
            if repo.pick(conn, shipment_id, product_id) == 0 and product_id is not None:
                fail(409, 'NOTHING_TO_PICK', 'No open picking task for this line')
    except psycopg.errors.CheckViolation as exc:
        _rule_violation(exc)
    return detail(shipment_id)


def tick(limit=50, budget_seconds=3.0):
    """One maintenance pass: due simulated steps, then pending order notifications."""
    deadline = time.monotonic() + budget_seconds
    advanced = 0
    while logistics_simulation_enabled() and advanced < limit and time.monotonic() < deadline:
        try:
            with transaction() as conn:
                parcel = repo.next_due(conn)
                if parcel is None:
                    break
                target, location, text, rng = simulate(parcel)
                _move(conn, parcel, target, location, text, rng, auto_pick=True)
            advanced += 1
        except psycopg.errors.CheckViolation:
            # A refused step must not block the queue behind it: the parcel waits for the staff.
            LOG.warning('Simulated step refused shipment_id=%s status=%s', parcel['shipment_id'], parcel['status'])
            with transaction() as conn:
                repo.park(conn, parcel['shipment_id'])
    return {'advanced': advanced, 'orders_notified': sync_pending(deadline)}


def sync_pending(deadline, shipment_id=None, limit=50):
    """Push SHIPPED / DELIVERED to Orders; an unavailable Orders keeps the notification for the next pass."""
    with transaction() as conn:
        pending = repo.pending_sync(conn, limit, shipment_id)
    notified = 0
    for row in pending:
        if time.monotonic() > deadline:
            break
        try:
            orders.fulfilment(row['order_id'], row['order_sync'])
            error = None
        except RemoteError as exc:
            if exc.status >= 500:
                continue  # retried by the next pass
            error = exc.code  # e.g. refunded meanwhile: recorded for the staff, not retried forever
        with transaction() as conn:
            repo.synced(conn, row['shipment_id'], row['order_sync'], error)
        notified += error is None
    return notified


def _public(conn, parcel, internal):
    view = {k: parcel[k] for k in PUBLIC_FIELDS}
    view['items'] = repo.items(conn, parcel['shipment_id'])
    view['events'] = repo.events(conn, parcel['shipment_id'])
    if not internal:
        for line in view['items']:
            line.pop('task_id')
    else:
        view.update({k: parcel[k] for k in ('next_step_at', 'order_sync', 'order_sync_error')})
    return view


def detail(shipment_id):
    with transaction() as conn:
        parcel = repo.by_id(conn, shipment_id)
        if parcel is None:
            fail(404, 'NOT_FOUND', 'Shipment not found')
        return _public(conn, parcel, internal=True)


def listing(status, warehouse_id, before_id, limit, include_test=True):
    with transaction() as conn:
        rows = repo.page(conn, status, warehouse_id, before_id, limit, include_test)
        return {'items': [{k: r[k] for k in PUBLIC_FIELDS + ['next_step_at', 'order_sync_error']} for r in rows],
                'open_counts': repo.open_counts(conn, include_test),
                'next_before_id': rows[-1]['shipment_id'] if len(rows) == limit else None}


def for_order(order_id, user):
    """Tracking of one order: its owner or staff. Ownership comes from the Orders API."""
    if not roles(user) & {'staff', 'admin'}:
        context = orders.order_context(order_id)
        if context['auth_user_id'] != user['user_id']:
            fail(404, 'NOT_FOUND', 'Order not found')
    else:
        require_staff(user)
    with transaction() as conn:
        return {'order_id': order_id, 'shipments': [_public(conn, p, internal=False) for p in repo.for_order(conn, order_id)]}
