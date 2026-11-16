"""Logistics rules enforced by PostgreSQL (step 5, migration 018). One negative test per rule.

Every probe runs in a transaction that is rolled back (TRIGGER_TEST_DATABASE=<database>, default market_db):
no fixture, order or stock row is left behind.
"""
import os
import sys
from itertools import count
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

DATABASE = os.environ.get('TRIGGER_TEST_DATABASE', 'market_db')
IDS = count(1)
PRODUCTS = (990_001, 990_002)
PATH = ['PICKING', 'PACKED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED']


@pytest.fixture
def connection():
    connection = db.pg(DATABASE)
    connection.execute('SELECT 1')
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def unique():
    return 960_000_000 + os.getpid() % 1000 * 1000 + next(IDS)


def warehouse(connection):
    wid = unique()
    connection.execute("INSERT INTO inventory.warehouses(warehouse_id,name,city,capacity_units,classification) "
                       "VALUES(%s,%s,'Tests',100000,'TEST')", (wid, f'Logistics rules {wid}'))
    for product in PRODUCTS:
        connection.execute('INSERT INTO inventory.stock(product_id,warehouse_id,quantity) VALUES(%s,%s,100)', (product, wid))
    return wid


def paid_order(connection, wid, lines=((PRODUCTS[0], 2),), status='COMMITTED'):
    """An order whose reservations are committed (the payment was captured) unless status says otherwise."""
    oid = unique()
    for product, quantity in lines:
        connection.execute('SELECT inventory.create_reservation(%s,%s,%s,%s)', (oid, product, wid, quantity))
    if status != 'ACTIVE':
        connection.execute('UPDATE inventory.reservations SET status=%s WHERE order_id=%s', (status, oid))
    return oid


def parcel(connection, oid, wid, lines=((PRODUCTS[0], 2),)):
    sid = connection.execute('INSERT INTO inventory.shipments(order_id,warehouse_id,carrier_id) VALUES(%s,%s,1) '
                             'RETURNING shipment_id', (oid, wid)).fetchone()['shipment_id']
    for product, quantity in lines:
        connection.execute('INSERT INTO inventory.shipment_items(shipment_id,product_id,quantity) VALUES(%s,%s,%s)',
                           (sid, product, quantity))
    return sid


def move(connection, sid, status):
    if status == 'PACKED':
        connection.execute("UPDATE inventory.picking_tasks SET status='PICKED' WHERE shipment_id=%s", (sid,))
    if status == 'SHIPPED':
        connection.execute("UPDATE inventory.shipments SET tracking_number='T'||shipment_id WHERE shipment_id=%s", (sid,))
    connection.execute('UPDATE inventory.shipments SET status=%s WHERE shipment_id=%s', (status, sid))


def walk(connection, sid, until):
    for status in PATH[:PATH.index(until) + 1]:
        move(connection, sid, status)


def refused(connection, message, action):
    with pytest.raises(psycopg.errors.CheckViolation, match=message), connection.transaction():
        action()


def shipment(connection, sid):
    return connection.execute('SELECT * FROM inventory.shipments WHERE shipment_id=%s', (sid,)).fetchone()


def test_full_delivery_is_tracked_once_per_status(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    walk(connection, sid, 'DELIVERED')
    row = shipment(connection, sid)
    events = [r['status'] for r in connection.execute(
        'SELECT status FROM inventory.shipment_events WHERE shipment_id=%s ORDER BY event_id', (sid,))]
    outbox = [r['event_type'] for r in connection.execute(
        "SELECT event_type FROM inventory.outbox_events WHERE aggregate_type='shipment' AND aggregate_id=%s "
        "ORDER BY occurred_at, event_type", (str(sid),))]
    assert events == ['PENDING'] + PATH
    assert sorted(outbox) == sorted('shipment.' + s.lower() for s in ['PENDING'] + PATH)
    assert row['shipped_at'] and row['delivered_at'] and row['packed_at'] and row['promised_at'] > row['shipped_at']
    assert row['delivery_attempts'] == 1 and row['order_sync'] == 'DELIVERED' and row['next_step_at'] is None


def test_new_shipment_must_start_pending(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid)
    refused(connection, 'must start PENDING', lambda: connection.execute(
        "INSERT INTO inventory.shipments(order_id,warehouse_id,carrier_id,status,tracking_number,shipped_at) "
        "VALUES(%s,%s,1,'SHIPPED','FAKE',now())", (oid, wid)))


@pytest.mark.parametrize('reached,target', [('PENDING', 'SHIPPED'), ('PICKING', 'DELIVERED'), ('SHIPPED', 'DELIVERED'),
                                            ('IN_TRANSIT', 'PACKED'), ('DELIVERED', 'IN_TRANSIT')])
def test_steps_cannot_be_skipped_or_reversed(connection, reached, target):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    if reached != 'PENDING':
        walk(connection, sid, reached)
    connection.execute("UPDATE inventory.shipments SET tracking_number=coalesce(tracking_number,'T'||shipment_id) "
                       'WHERE shipment_id=%s', (sid,))
    refused(connection, 'Invalid shipment transition', lambda: connection.execute(
        'UPDATE inventory.shipments SET status=%s WHERE shipment_id=%s', (target, sid)))


def test_parcel_cannot_be_packed_before_picking(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    move(connection, sid, 'PICKING')
    refused(connection, 'before every line is picked', lambda: connection.execute(
        "UPDATE inventory.shipments SET status='PACKED' WHERE shipment_id=%s", (sid,)))
    move(connection, sid, 'PACKED')


def test_empty_parcel_cannot_be_packed(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid, lines=())
    move(connection, sid, 'PICKING')
    refused(connection, 'before every line is picked', lambda: connection.execute(
        "UPDATE inventory.shipments SET status='PACKED' WHERE shipment_id=%s", (sid,)))


def test_unpaid_order_cannot_ship(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid, status='ACTIVE')  # stock reserved, payment not captured
    refused(connection, 'exceeds the paid quantity', lambda: parcel(connection, oid, wid))


def test_released_reservation_cannot_ship(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid, status='RELEASED')  # payment refused, stock released
    refused(connection, 'exceeds the paid quantity', lambda: parcel(connection, oid, wid))


def test_shipped_quantity_cannot_exceed_paid_quantity(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid)  # 2 units paid
    refused(connection, 'exceeds the paid quantity', lambda: parcel(connection, oid, wid, lines=((PRODUCTS[0], 3),)))
    sid = parcel(connection, oid, wid, lines=((PRODUCTS[0], 1),))
    refused(connection, 'exceeds the paid quantity', lambda: connection.execute(
        'UPDATE inventory.shipment_items SET quantity=3 WHERE shipment_id=%s', (sid,)))
    refused(connection, 'exceeds the paid quantity', lambda: connection.execute(
        'INSERT INTO inventory.shipment_items(shipment_id,product_id,quantity) VALUES(%s,%s,1)', (sid, PRODUCTS[1])))


def test_parcel_contents_are_frozen_once_packed(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid, lines=((PRODUCTS[0], 2), (PRODUCTS[1], 1)))
    sid = parcel(connection, oid, wid, lines=((PRODUCTS[0], 1),))
    walk(connection, sid, 'SHIPPED')
    refused(connection, 'frozen once packed', lambda: connection.execute(
        'UPDATE inventory.shipment_items SET quantity=2 WHERE shipment_id=%s', (sid,)))
    refused(connection, 'frozen once packed', lambda: connection.execute(
        'INSERT INTO inventory.shipment_items(shipment_id,product_id,quantity) VALUES(%s,%s,1)', (sid, PRODUCTS[1])))


def test_changed_line_must_be_picked_again(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid)
    sid = parcel(connection, oid, wid, lines=((PRODUCTS[0], 1),))
    move(connection, sid, 'PICKING')
    connection.execute("UPDATE inventory.picking_tasks SET status='PICKED' WHERE shipment_id=%s", (sid,))
    connection.execute('UPDATE inventory.shipment_items SET quantity=2 WHERE shipment_id=%s', (sid,))
    task = connection.execute('SELECT quantity,status,picked_at FROM inventory.picking_tasks WHERE shipment_id=%s', (sid,)).fetchone()
    assert (task['quantity'], task['status'], task['picked_at']) == (2, 'OPEN', None)


def test_shipped_parcel_needs_a_tracking_number(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    walk(connection, sid, 'PACKED')
    refused(connection, 'shipments_check', lambda: connection.execute(
        "UPDATE inventory.shipments SET status='SHIPPED' WHERE shipment_id=%s", (sid,)))


def test_identity_tracking_number_and_carrier_are_frozen(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    refused(connection, 'identity is immutable', lambda: connection.execute(
        'UPDATE inventory.shipments SET order_id=order_id+1 WHERE shipment_id=%s', (sid,)))
    connection.execute("UPDATE inventory.shipments SET carrier_id=2 WHERE shipment_id=%s", (sid,))  # allowed before shipping
    walk(connection, sid, 'SHIPPED')
    refused(connection, 'Tracking number is immutable', lambda: connection.execute(
        "UPDATE inventory.shipments SET tracking_number='OTHER' WHERE shipment_id=%s", (sid,)))
    refused(connection, 'Carrier cannot change', lambda: connection.execute(
        'UPDATE inventory.shipments SET carrier_id=1 WHERE shipment_id=%s', (sid,)))


def test_parcel_cannot_be_cancelled_once_shipped(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    move(connection, sid, 'CANCELLED')  # allowed before it leaves the warehouse
    other_wid = warehouse(connection)
    shipped = parcel(connection, paid_order(connection, other_wid), other_wid)
    walk(connection, shipped, 'SHIPPED')
    refused(connection, 'Invalid shipment transition', lambda: connection.execute(
        "UPDATE inventory.shipments SET status='CANCELLED' WHERE shipment_id=%s", (shipped,)))


def test_failed_delivery_retries_then_returns(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    walk(connection, sid, 'OUT_FOR_DELIVERY')
    for status in ['DELIVERY_FAILED', 'OUT_FOR_DELIVERY', 'DELIVERY_FAILED', 'RETURNED']:
        move(connection, sid, status)
    row = shipment(connection, sid)
    assert (row['status'], row['delivery_attempts'], row['delivered_at'], row['order_sync']) == ('RETURNED', 2, None, 'SHIPPED')
    refused(connection, 'Invalid shipment transition', lambda: connection.execute(
        "UPDATE inventory.shipments SET status='DELIVERED' WHERE shipment_id=%s", (sid,)))


def test_order_is_delivered_with_its_last_parcel(connection):
    first, second = warehouse(connection), warehouse(connection)
    oid = unique()
    for wid in (first, second):
        connection.execute('SELECT inventory.create_reservation(%s,%s,%s,1)', (oid, PRODUCTS[0], wid))
    connection.execute("UPDATE inventory.reservations SET status='COMMITTED' WHERE order_id=%s", (oid,))
    parcels = [parcel(connection, oid, wid, lines=((PRODUCTS[0], 1),)) for wid in (first, second)]
    walk(connection, parcels[0], 'DELIVERED')
    assert shipment(connection, parcels[0])['order_sync'] == 'SHIPPED'  # the other parcel is still on its way
    walk(connection, parcels[1], 'DELIVERED')
    assert shipment(connection, parcels[1])['order_sync'] == 'DELIVERED'


def test_tracking_history_is_append_only(connection):
    wid = warehouse(connection)
    sid = parcel(connection, paid_order(connection, wid), wid)
    refused(connection, 'append-only', lambda: connection.execute(
        "UPDATE inventory.shipment_events SET status='DELIVERED' WHERE shipment_id=%s", (sid,)))
    refused(connection, 'append-only', lambda: connection.execute(
        'DELETE FROM inventory.shipment_events WHERE shipment_id=%s', (sid,)))


def test_historical_import_records_past_parcels_as_they_were(connection):
    wid = warehouse(connection)
    connection.execute("SELECT set_config('market.seed_snapshot','on',true)")
    sid = connection.execute('''INSERT INTO inventory.shipments(order_id,warehouse_id,carrier_id,status,tracking_number,
        created_at,packed_at,shipped_at,delivered_at,delivery_attempts) VALUES(%s,%s,1,'DELIVERED','HIST'||%s,
        now()-interval '5 days',now()-interval '5 days',now()-interval '4 days',now()-interval '2 days',1)
        RETURNING shipment_id''', (unique(), wid, unique())).fetchone()['shipment_id']
    connection.execute('INSERT INTO inventory.shipment_items(shipment_id,product_id,quantity) VALUES(%s,%s,1)', (sid, PRODUCTS[0]))
    assert connection.execute('SELECT count(*) AS n FROM inventory.shipment_events WHERE shipment_id=%s', (sid,)).fetchone()['n'] == 0
