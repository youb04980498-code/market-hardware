"""Historical product returns of the volume dataset (step 9): one return per delivered parcel of a refunded order.

In the generated history a refunded order was either never delivered (its parcels came back after two failed
attempts: RETURNED, no product return) or delivered and then sent back by the customer: those are the returns
generated here. Dates follow the rules of migration 022: requested within 14 days of the delivery, decided,
received, then refunded at the order's refund time. All the parcel's lines come back; 85 % are restocked.
The refunds of an order add up exactly to what was paid (promotion discount included).

Own generator per order (seed + order id): the files written before step 9 are unchanged.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta

RETURN_ID_START = 90_000_001
REASONS = ['Ne correspond pas à mon besoin', 'Erreur de commande', 'Article défectueux', 'Incompatible avec ma configuration',
           'Trouvé moins cher ailleurs', 'Livraison trop tardive']
RETURN_COLUMNS = ['return_id', 'shipment_id', 'order_id', 'status', 'reason', 'requested_at', 'decided_at', 'received_at',
                  'refunded_at', 'refund_cents', 'payment_refund_id']
ITEM_COLUMNS = ['return_id', 'product_id', 'quantity', 'unit_price_cents', 'disposition']


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def build(data: dict, seed: int, iso) -> dict:
    orders = {o['order_id']: o for o in data['orders'] if o['status'] == 'REFUNDED'}
    parcels = defaultdict(list)
    for parcel in data['shipments']:
        if parcel['order_id'] in orders:
            parcels[parcel['order_id']].append(parcel)
    lines = defaultdict(list)
    for item in data['shipment_items']:
        lines[item['shipment_id']].append(item)
    prices = {(i['order_id'], i['product_id']): i['unit_price_cents'] for i in data['order_items'] if i['order_id'] in orders}
    returns, items, rid = [], [], RETURN_ID_START
    for oid in sorted(parcels):
        group = [p for p in parcels[oid] if p['status'] == 'DELIVERED']
        if not group or len(group) != len(parcels[oid]):
            continue  # never delivered: the parcels came back, there is nothing to return
        order = orders[oid]
        rng = random.Random(f'{seed}-return-{oid}')
        refunded_at = parse(order['updated_at'])
        values = [sum(i['quantity'] * prices[(oid, i['product_id'])] for i in lines[p['shipment_id']]) for p in group]
        subtotal = sum(values)
        # Shares of the paid total, the last parcel taking the rounding remainder.
        shares = [order['total_cents'] * v // subtotal for v in values[:-1]]
        shares.append(order['total_cents'] - sum(shares))
        reason = rng.choice(REASONS)
        for parcel, refund in zip(group, shares):
            delivered = parse(parcel['delivered_at'])
            span = refunded_at - delivered
            # Requested within the 14-day window and early enough to be processed before the refund.
            requested = delivered + min(timedelta(days=13), span * rng.uniform(0.1, 0.4))
            decided = requested + (refunded_at - requested) * rng.uniform(0.05, 0.2)
            received = decided + (refunded_at - decided) * rng.uniform(0.3, 0.8)
            returns.append({'return_id': rid, 'shipment_id': parcel['shipment_id'], 'order_id': oid, 'status': 'REFUNDED',
                            'reason': reason, 'requested_at': iso(requested), 'decided_at': iso(decided),
                            'received_at': iso(received), 'refunded_at': iso(refunded_at), 'refund_cents': refund,
                            'payment_refund_id': f'volume-refund-{oid}-{parcel["shipment_id"]}'})
            for line in sorted(lines[parcel['shipment_id']], key=lambda i: i['product_id']):
                items.append({'return_id': rid, 'product_id': line['product_id'], 'quantity': line['quantity'],
                              'unit_price_cents': prices[(oid, line['product_id'])],
                              'disposition': 'RESTOCK' if rng.random() < 0.85 else 'SCRAP'})
            rid += 1
    return {'returns': returns, 'return_items': items}


def summary(data: dict) -> dict:
    dispositions = Counter(i['disposition'] for i in data['return_items'])
    return {'returns': len(data['returns']), 'orders': len({r['order_id'] for r in data['returns']}),
            'refund_cents': sum(r['refund_cents'] for r in data['returns']),
            'units_restocked': sum(i['quantity'] for i in data['return_items'] if i['disposition'] == 'RESTOCK'),
            'units_scrapped': sum(i['quantity'] for i in data['return_items'] if i['disposition'] == 'SCRAP'),
            'lines_by_disposition': dict(sorted(dispositions.items()))}
