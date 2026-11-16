"""Historical logistics of the volume dataset (step 5): parcels, picking, tracking events.

Every PAID, SHIPPED, DELIVERED or REFUNDED order gets one parcel per warehouse of its lines (an order whose
parts come from two warehouses ships in two parcels). Timelines follow the state machine of migration 018
and end exactly where the order status says (order updated_at = first parcel shipped for SHIPPED orders,
last parcel delivered for DELIVERED ones). Warehouses are slower, deliveries fail more often and parcels
are more often late around Black Friday and Christmas.

Each order draws from its own generator (seed + order id): the files written before step 5 are unchanged.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta

SHIPMENT_ID_START = 60_000_001
PICKING_TASK_ID_START = 70_000_001
SHIPMENT_EVENT_ID_START = 80_000_001

# Simulated carriers created by migration 018: id -> (service level, promised transit days).
CARRIERS = {1: ('STANDARD', 3), 2: ('EXPRESS', 1), 3: ('RELAY', 4)}
CARRIER_SHARE = {1: 0.60, 2: 0.25, 3: 0.15}
BLACK_FRIDAY = {'Semaine Black Friday', 'Black Friday', 'Week-end Black Friday', 'Cyber Monday', 'Lendemain Cyber Monday'}
CHRISTMAS = {'Achats de Noel', 'Avant Noel', 'Reveillon'}
# Share of parcels delivered after their promise, first delivery attempt failing, warehouse hours to ship.
LATE_RATE = {'normal': 0.04, 'christmas': 0.12, 'black_friday': 0.20}
FAILED_ATTEMPT_RATE = {'normal': 0.03, 'christmas': 0.06, 'black_friday': 0.08}
PROCESSING_HOURS = {'normal': (2, 20), 'christmas': (6, 30), 'black_friday': (12, 48)}
RETURNED_SHARE_OF_REFUNDS = 0.25
HUBS = ['Plateforme de tri de Paris-Nord', 'Plateforme de tri de Lyon', 'Plateforme de tri de Bordeaux',
        'Plateforme de tri de Lille', 'Plateforme de tri de Strasbourg']
DOOR = 'Adresse de livraison'
AGENCY = 'Agence de livraison locale'
SHIPMENT_COLUMNS = ['shipment_id', 'order_id', 'warehouse_id', 'carrier_id', 'status', 'tracking_number', 'promised_at',
                    'created_at', 'updated_at', 'packed_at', 'shipped_at', 'delivered_at', 'delivery_attempts']


def pressure(day, events) -> str:
    label = events.get(day, {}).get('label')
    return 'black_friday' if label in BLACK_FRIDAY else 'christmas' if label in CHRISTMAS else 'normal'


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def between(rng, start: datetime, end: datetime, low: float, high: float) -> datetime:
    return start + (end - start) * rng.uniform(low, high)


def weighted(rng, carriers):
    total = sum(CARRIER_SHARE[c] for c in carriers)
    roll, acc = rng.random() * total, 0.0
    for carrier in carriers:
        acc += CARRIER_SHARE[carrier]
        if roll < acc:
            return carrier
    return carriers[-1]


def carrier_for(rng):
    return weighted(rng, list(CARRIERS))


def schedule(rng, level, created, delivered):
    """Carrier and hand-over time of a delivered parcel: late (delivered after its promise) at the period's rate."""
    window = (delivered - created).total_seconds() / 3600
    low, high = PROCESSING_HOURS[level]
    if rng.random() < LATE_RATE[level]:
        can_be_late = [c for c in CARRIERS if CARRIERS[c][1] * 24 < window - low - 0.5]
        if can_be_late:
            carrier = weighted(rng, can_be_late)
            latest = window - CARRIERS[carrier][1] * 24 - 0.5  # handed over before: delivered after the promise
            return carrier, created + timedelta(hours=rng.uniform(low, min(high, latest)))
    carrier = carrier_for(rng)
    earliest = window - CARRIERS[carrier][1] * 24 + rng.uniform(0.5, 6)  # handed over after: on time
    hours = min(max(rng.uniform(low, high), earliest), window - 12)
    return carrier, created + timedelta(hours=hours)


def build(data: dict, reference: datetime, seed: int, iso) -> dict:
    events_by_day = data['events']
    lines = defaultdict(list)
    for item in data['order_items']:
        lines[item['order_id']].append(item)
    warehouse_names = {w['warehouse_id']: w['name'] for w in data['warehouses']}
    shipments, items, tasks, tracking = [], [], [], []
    sid, tid, eid = SHIPMENT_ID_START, PICKING_TASK_ID_START, SHIPMENT_EVENT_ID_START

    for order in data['orders']:
        status = order['status']
        if status not in ('PAID', 'SHIPPED', 'DELIVERED', 'REFUNDED'):
            continue
        rng = random.Random(f'{seed}-ship-{order["order_id"]}')
        created, updated = parse(order['created_at']), parse(order['updated_at'])
        level = pressure(created.date(), events_by_day)
        paid = created + timedelta(seconds=rng.randint(30, 240))
        groups = defaultdict(list)
        for line in lines[order['order_id']]:
            groups[line['warehouse_id']].append(line)
        returned = status == 'REFUNDED' and rng.random() < RETURNED_SHARE_OF_REFUNDS
        if status == 'DELIVERED':
            final = updated
        elif status == 'REFUNDED':  # delivered (or given back) before the refund
            final = min(created + timedelta(hours=rng.uniform(36, 120)), updated - timedelta(hours=1))
        count = len(groups)
        for index, warehouse in enumerate(sorted(groups)):
            depot = 'Entrepôt ' + warehouse_names[warehouse]
            timeline = [('PENDING', paid + timedelta(minutes=1), depot, '')]
            attempts, shipped, delivered = 0, None, None
            if status in ('DELIVERED', 'REFUNDED'):
                delivered = final if index == count - 1 else final - timedelta(hours=rng.uniform(0, 10))
                delivered = max(delivered, created + timedelta(hours=14))
                carrier, shipped = schedule(rng, level, created, delivered) if not returned else (carrier_for(rng), None)
                if returned:
                    shipped = created + timedelta(hours=min(rng.uniform(*PROCESSING_HOURS[level]),
                                                            (delivered - created).total_seconds() / 3600 - 12))
            else:
                carrier = carrier_for(rng)
            if status == 'SHIPPED':
                shipped = updated if index == 0 else updated + timedelta(hours=rng.uniform(0, 6))
                if shipped > reference:
                    shipped = None  # still in the warehouse at the end of the period
            if shipped is not None:
                picking = between(rng, paid, shipped, 0.10, 0.40)
                packed = between(rng, picking, shipped, 0.30, 0.80)
            else:
                elapsed = reference - paid
                picking = paid + min(elapsed * 0.4, timedelta(hours=1)) if elapsed > timedelta(hours=1) else None
                packed = paid + min(elapsed * 0.8, timedelta(hours=4)) if elapsed > timedelta(hours=4) else None
            if picking:
                timeline.append(('PICKING', picking, depot, ''))
            if packed:
                timeline.append(('PACKED', packed, depot, ''))
            if shipped is not None:
                timeline.append(('SHIPPED', shipped, depot, ''))
                end = delivered if delivered else reference
                in_transit = between(rng, shipped, end, 0.05, 0.20) if delivered else shipped + timedelta(hours=3)
                if in_transit <= end:
                    timeline.append(('IN_TRANSIT', in_transit, rng.choice(HUBS), ''))
                if delivered is None:  # SHIPPED order: on its way at the end of the period
                    if reference - shipped > timedelta(hours=36):
                        timeline.append(('OUT_FOR_DELIVERY', shipped + timedelta(hours=30), AGENCY, ''))
                        attempts = 1
                elif returned:
                    for share in (0.35, 0.65):
                        attempt = between(rng, shipped, delivered, share, share + 0.05)
                        timeline.append(('OUT_FOR_DELIVERY', attempt, AGENCY, ''))
                        timeline.append(('DELIVERY_FAILED', attempt + timedelta(hours=3), DOOR, 'Destinataire absent'))
                    timeline.append(('RETURNED', delivered, depot, "Retour à l'entrepôt"))
                    attempts = 2
                else:
                    if rng.random() < FAILED_ATTEMPT_RATE[level]:
                        attempt = between(rng, shipped, delivered, 0.45, 0.60)
                        timeline.append(('OUT_FOR_DELIVERY', attempt, AGENCY, ''))
                        timeline.append(('DELIVERY_FAILED', attempt + (delivered - shipped) * 0.08, DOOR, 'Destinataire absent'))
                        attempts += 1
                    timeline.append(('OUT_FOR_DELIVERY', between(rng, shipped, delivered, 0.90, 0.97), AGENCY, ''))
                    timeline.append(('DELIVERED', delivered, DOOR, ''))
                    attempts += 1
            final_status = timeline[-1][0]
            level_letter = CARRIERS[carrier][0][0]
            shipments.append({
                'shipment_id': sid, 'order_id': order['order_id'], 'warehouse_id': warehouse, 'carrier_id': carrier,
                'status': final_status,
                'tracking_number': f'MH{level_letter}{sid:010d}' if shipped is not None else '',
                'promised_at': iso(shipped + timedelta(days=CARRIERS[carrier][1])) if shipped is not None else '',
                'created_at': iso(timeline[0][1]), 'updated_at': iso(timeline[-1][1]),
                'packed_at': iso(packed) if packed else '', 'shipped_at': iso(shipped) if shipped is not None else '',
                'delivered_at': iso(delivered) if final_status == 'DELIVERED' else '', 'delivery_attempts': attempts})
            for line in sorted(groups[warehouse], key=lambda x: x['product_id']):
                items.append({'shipment_id': sid, 'product_id': line['product_id'], 'quantity': line['quantity']})
                picked = between(rng, picking, packed, 0.5, 0.95) if packed else None
                tasks.append({'task_id': tid, 'shipment_id': sid, 'product_id': line['product_id'],
                              'quantity': line['quantity'], 'status': 'PICKED' if picked else 'OPEN',
                              'picked_at': iso(picked) if picked else ''})
                tid += 1
            for state, moment, location, detail in timeline:
                tracking.append({'event_id': eid, 'shipment_id': sid, 'status': state, 'occurred_at': iso(moment),
                                 'location': location, 'detail': detail})
                eid += 1
            sid += 1
    return {'shipments': shipments, 'shipment_items': items, 'picking_tasks': tasks, 'shipment_events': tracking}


def summary(data: dict) -> dict:
    """Parcels by status, and late / failed-attempt rates of delivered parcels by period."""
    level_of = {}
    for order in data['orders']:
        level_of[order['order_id']] = pressure(parse(order['created_at']).date(), data['events'])
    failed = {e['shipment_id'] for e in data['shipment_events'] if e['status'] == 'DELIVERY_FAILED'}
    delivered, late, failures = Counter(), Counter(), Counter()
    for parcel in data['shipments']:
        if parcel['status'] != 'DELIVERED':
            continue
        level = level_of[parcel['order_id']]
        delivered[level] += 1
        late[level] += parcel['delivered_at'] > parcel['promised_at']
        failures[level] += parcel['shipment_id'] in failed
    orders = len({p['order_id'] for p in data['shipments']})
    return {
        'parcels_by_status': dict(sorted(Counter(p['status'] for p in data['shipments']).items())),
        'orders_with_parcels': orders,
        'parcels_per_order': round(len(data['shipments']) / orders, 3) if orders else 0,
        'delivered_parcels_by_period': dict(sorted(delivered.items())),
        'late_rate_by_period': {k: round(late[k] / delivered[k], 4) for k in sorted(delivered)},
        'failed_first_attempt_rate_by_period': {k: round(failures[k] / delivered[k], 4) for k in sorted(delivered)},
    }
