"""Logistics from payment to delivery through the real gateway (step 5).

A paid order opens its parcel; staff move it, or the simulated warehouse and carrier (checkout-saga
maintenance loop) do; Orders follows (SHIPPED, DELIVERED) through its internal API; the tracking history
and the outbox events are written by the database. Uses the Phase 4 development accounts and isolated
TEST warehouses. The checkout-saga worker must be running (it drives the Saga and the simulated carrier).
"""
import time
from uuid import uuid4

from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request, wait_order

from data.seeds.phase2 import pg

PATH = ['PENDING', 'PICKING', 'PACKED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED']


def paid_order(c, quantity=2, who='customer'):
    wid = request('POST', '/api/inventory/warehouses', c['tokens']['admin'],
        {'name': 'Step5 ' + str(uuid4()), 'city': 'Tests', 'capacity_units': 1000, 'classification': 'TEST'},
        expected=(201,)).json()['warehouse_id']
    request('POST', '/api/inventory/adjustments', c['tokens']['admin'],
            {'product_id': 1001, 'warehouse_id': wid, 'delta': 10, 'reason': 'Step 5 verification'}, key=uuid4())
    body = {'items': [{'product_id': 1001, 'quantity': quantity}], 'warehouse_id': wid}
    oid = request('POST', '/api/orders', c['tokens'][who], body, key=uuid4(), expected=(200, 201, 202)).json()['order_id']
    wait_order(c, oid, 'PAID')
    return oid, wid


def tracking(c, oid, who='customer', expected=(200,)):
    return request('GET', f'/api/inventory/shipments/order/{oid}', c['tokens'][who], expected=expected).json()


def hold(sid):
    """Takes the parcel out of the simulation so the staff steps below are not raced by the simulated carrier."""
    with pg() as conn:
        conn.execute('UPDATE inventory.shipments SET next_step_at=NULL WHERE shipment_id=%s', (sid,))


def advance(c, sid, status, expected=(200,)):
    return request('POST', f'/api/inventory/shipments/{sid}/advance', c['tokens']['admin'], {'status': status},
                   expected=expected).json()


def order_status(c, oid):
    return request('GET', f'/api/orders/{oid}', c['tokens']['admin']).json()['status']


def test_paid_order_opens_its_parcel_visible_to_its_owner_only(commerce):
    oid, wid = paid_order(commerce)
    view = tracking(commerce, oid)
    [parcel] = view['shipments']
    assert (parcel['status'], parcel['warehouse_id'], parcel['carrier_code']) == ('PENDING', wid, 'SIM_STANDARD')
    assert [(i['product_id'], i['quantity']) for i in parcel['items']] == [(1001, 2)]
    assert [e['status'] for e in parcel['events']] == ['PENDING']
    assert 'order_sync' not in parcel and 'next_step_at' not in parcel  # internal fields stay internal
    assert tracking(commerce, oid, 'other', expected=(404,))['error']['code'] == 'NOT_FOUND'
    request('GET', '/api/inventory/shipments', commerce['tokens']['customer'], expected=(403,))
    advance_body = {'status': 'PICKING'}
    request('POST', f"/api/inventory/shipments/{parcel['shipment_id']}/advance", commerce['tokens']['customer'],
            advance_body, expected=(403,))


def test_staff_take_a_parcel_to_the_door_and_orders_follow(commerce):
    oid, _ = paid_order(commerce)
    sid = tracking(commerce, oid)['shipments'][0]['shipment_id']
    hold(sid)
    assert advance(commerce, sid, 'SHIPPED', expected=(409,))['error']['code'] == 'INVALID_SHIPMENT_TRANSITION'
    advance(commerce, sid, 'PICKING')
    assert advance(commerce, sid, 'PACKED', expected=(409,))['error']['code'] == 'PICKING_INCOMPLETE'
    request('POST', f'/api/inventory/shipments/{sid}/pick', commerce['tokens']['admin'])
    advance(commerce, sid, 'PACKED')
    assert order_status(commerce, oid) == 'PAID'
    shipped = advance(commerce, sid, 'SHIPPED')
    assert shipped['tracking_number'] and shipped['promised_at'] and shipped['order_sync'] is None
    assert order_status(commerce, oid) == 'SHIPPED'
    for status in ['IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED']:
        advance(commerce, sid, status)
    assert order_status(commerce, oid) == 'DELIVERED'
    parcel = tracking(commerce, oid)['shipments'][0]
    assert [e['status'] for e in parcel['events']] == PATH
    assert parcel['delivery_attempts'] == 1 and parcel['delivered_at']
    with pg() as conn:
        published = {r['event_type'] for r in conn.execute(
            "SELECT event_type FROM inventory.outbox_events WHERE aggregate_type='shipment' AND aggregate_id=%s", (str(sid),))}
    assert published == {'shipment.' + s.lower() for s in PATH}
    assert advance(commerce, sid, 'RETURNED', expected=(409,))['error']['code'] == 'INVALID_SHIPMENT_TRANSITION'


def test_refunded_order_is_not_moved_by_a_late_delivery(commerce):
    oid, _ = paid_order(commerce)
    sid = tracking(commerce, oid)['shipments'][0]['shipment_id']
    hold(sid)
    advance(commerce, sid, 'PICKING')
    request('POST', f'/api/inventory/shipments/{sid}/pick', commerce['tokens']['admin'])
    for status in ['PACKED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY']:
        advance(commerce, sid, status)
    # Refunded by the staff through the payment service while the parcel is out for delivery
    # (payment REFUNDED, order REFUNDED: the platform stays consistent).
    order = request('GET', f'/api/orders/{oid}', commerce['tokens']['admin']).json()
    request('POST', f"/api/payments/{order['saga']['payment_id']}/refund", commerce['tokens']['admin'],
            {'amount_cents': order['total_cents']}, key=uuid4())
    assert order_status(commerce, oid) == 'REFUNDED'
    delivered = advance(commerce, sid, 'DELIVERED')
    assert delivered['order_sync'] is None and delivered['order_sync_error'] == 'ORDER_NOT_FULFILLABLE'
    assert order_status(commerce, oid) == 'REFUNDED'


def test_simulated_warehouse_and_carrier_deliver_the_order(commerce):
    """Due steps are run by the checkout-saga maintenance loop; the test only brings each due time forward."""
    oid, _ = paid_order(commerce, quantity=1)
    deadline = time.monotonic() + 200
    while time.monotonic() < deadline:
        with pg() as conn:
            row = conn.execute('UPDATE inventory.shipments SET next_step_at=now() WHERE order_id=%s AND next_step_at IS NOT NULL '
                               'RETURNING status', (oid,)).fetchone()
        parcel = tracking(commerce, oid)['shipments'][0]
        if parcel['status'] in ('DELIVERED', 'RETURNED') and row is None:
            break
        time.sleep(1)
    seen = [e['status'] for e in parcel['events']]
    assert parcel['status'] in ('DELIVERED', 'RETURNED'), seen
    assert seen[:6] == PATH[:6]
    assert all(e['location'] for e in parcel['events'][1:])
    if parcel['status'] == 'DELIVERED':
        deadline = time.monotonic() + 30
        while order_status(commerce, oid) != 'DELIVERED' and time.monotonic() < deadline:
            time.sleep(1)
        assert order_status(commerce, oid) == 'DELIVERED'


def test_staff_dashboard_shows_indicators_and_a_late_parcel(commerce):
    """Step 7: indicators over a period, open parcels and the late-delivery alert (staff only)."""
    request('GET', '/api/inventory/logistics/overview', commerce['tokens']['customer'], expected=(403,))
    request('GET', '/api/inventory/logistics/alerts', commerce['tokens']['customer'], expected=(403,))
    refused = request('GET', '/api/inventory/logistics/overview?start=2026-02-01&end=2026-01-01',
                      commerce['tokens']['admin'], expected=(422,)).json()
    assert refused['error']['code'] == 'INVALID_PERIOD'
    history = request('GET', '/api/inventory/logistics/overview?start=2025-11-01&end=2025-12-01',
                      commerce['tokens']['admin']).json()
    if history['total']['delivered']:  # volume dataset loaded: indicators come from the historical parcels
        assert 0 < history['total']['on_time_rate'] <= 1 and history['total']['ship_hours_p50'] > 0
        assert sum(w['delivered'] for w in history['warehouses']) == history['total']['delivered']

    oid, _ = paid_order(commerce)
    sid = tracking(commerce, oid)['shipments'][0]['shipment_id']
    hold(sid)
    advance(commerce, sid, 'PICKING')
    request('POST', f'/api/inventory/shipments/{sid}/pick', commerce['tokens']['admin'])
    for status in ['PACKED', 'SHIPPED']:
        advance(commerce, sid, status)
    with pg() as conn:  # the carrier's promise is already behind us
        conn.execute("UPDATE inventory.shipments SET promised_at=now()-interval '1 hour' WHERE shipment_id=%s", (sid,))
    alerts = request('GET', '/api/inventory/logistics/alerts?limit=500&include_test=true', commerce['tokens']['admin']).json()
    late = [a for a in alerts['items'] if a['shipment_id'] == sid]
    assert late and late[0]['kind'] == 'LATE_DELIVERY' and alerts['counts']['late_delivery'] >= 1
    overview = request('GET', '/api/inventory/logistics/overview?include_test=true', commerce['tokens']['admin']).json()
    assert overview['open_parcels'].get('SHIPPED', 0) >= 1 and overview['alerts']['late_delivery'] >= 1
    assert overview['total']['shipped'] >= 1  # this parcel left today
