"""Product return rules enforced by PostgreSQL (step 9, migration 022). One negative test per rule.

Every probe runs in a rolled-back transaction (TRIGGER_TEST_DATABASE=<database>, default market_db).
"""
import psycopg
import pytest
from test_logistics_rules import PRODUCTS, paid_order, parcel, refused, walk, warehouse
from test_logistics_rules import connection as connection  # noqa: PLC0414 -- pytest fixture re-export


def delivered(connection, lines=((PRODUCTS[0], 3), (PRODUCTS[1], 1))):
    wid = warehouse(connection)
    oid = paid_order(connection, wid, lines=lines)
    sid = parcel(connection, oid, wid, lines=lines)
    walk(connection, sid, 'DELIVERED')
    return oid, sid, wid


def request(connection, oid, sid, lines=((PRODUCTS[0], 1),), reason='Ne convient pas'):
    rid = connection.execute('INSERT INTO inventory.returns(shipment_id,order_id,reason) VALUES(%s,%s,%s) RETURNING return_id',
                             (sid, oid, reason)).fetchone()['return_id']
    for product, quantity in lines:
        connection.execute('INSERT INTO inventory.return_items(return_id,product_id,quantity,unit_price_cents) VALUES(%s,%s,%s,%s)',
                           (rid, product, quantity, 10000))
    return rid


def status(connection, rid, value, **fields):
    sets = ', '.join(['status=%s'] + [f'{k}=%s' for k in fields])
    connection.execute(f'UPDATE inventory.returns SET {sets} WHERE return_id=%s', (value, *fields.values(), rid))


def stock(connection, wid, product):
    return connection.execute('SELECT quantity FROM inventory.stock WHERE product_id=%s AND warehouse_id=%s',
                              (product, wid)).fetchone()['quantity']


def test_full_return_restocks_and_records_the_refund(connection):
    oid, sid, wid = delivered(connection)
    before = stock(connection, wid, PRODUCTS[0])
    rid = request(connection, oid, sid, lines=((PRODUCTS[0], 2), (PRODUCTS[1], 1)))
    status(connection, rid, 'APPROVED')
    connection.execute("UPDATE inventory.return_items SET disposition='RESTOCK' WHERE return_id=%s AND product_id=%s", (rid, PRODUCTS[0]))
    connection.execute("UPDATE inventory.return_items SET disposition='SCRAP' WHERE return_id=%s AND product_id=%s", (rid, PRODUCTS[1]))
    status(connection, rid, 'RECEIVED')
    assert stock(connection, wid, PRODUCTS[0]) == before + 2
    audit = connection.execute("SELECT delta FROM inventory.adjustments WHERE reason=%s", (f'Return #{rid} restocked',)).fetchall()
    assert [a['delta'] for a in audit] == [2]  # the scrapped line is not restocked
    status(connection, rid, 'REFUNDED', refund_cents=30000, payment_refund_id='refund-1')
    row = connection.execute('SELECT * FROM inventory.returns WHERE return_id=%s', (rid,)).fetchone()
    assert row['decided_at'] and row['received_at'] and row['refunded_at'] and row['requested_at']


def test_only_a_delivered_parcel_can_be_returned(connection):
    wid = warehouse(connection)
    oid = paid_order(connection, wid)
    sid = parcel(connection, oid, wid)
    walk(connection, sid, 'IN_TRANSIT')
    refused(connection, 'Only a delivered parcel', lambda: request(connection, oid, sid))


def test_return_window_closes_14_days_after_delivery(connection):
    oid, sid, _ = delivered(connection)
    connection.execute("UPDATE inventory.shipments SET delivered_at=now()-interval '15 days' WHERE shipment_id=%s", (sid,))
    refused(connection, 'Return window closed', lambda: request(connection, oid, sid))


def test_the_parcel_must_belong_to_the_order(connection):
    oid, sid, _ = delivered(connection)
    refused(connection, 'does not belong', lambda: request(connection, oid + 1, sid))


def test_new_return_must_start_requested(connection):
    oid, sid, _ = delivered(connection)
    refused(connection, 'must start REQUESTED', lambda: connection.execute(
        "INSERT INTO inventory.returns(shipment_id,order_id,reason,status,decided_at) VALUES(%s,%s,'x x x','APPROVED',now())",
        (sid, oid)))


def test_never_more_than_delivered_even_over_several_returns(connection):
    oid, sid, _ = delivered(connection)  # 3 units of PRODUCTS[0] delivered
    refused(connection, 'exceeds the delivered quantity', lambda: request(connection, oid, sid, lines=((PRODUCTS[0], 4),)))
    first = request(connection, oid, sid, lines=((PRODUCTS[0], 2),))
    refused(connection, 'exceeds the delivered quantity', lambda: request(connection, oid, sid, lines=((PRODUCTS[0], 2),)))
    status(connection, first, 'REJECTED', rejection_reason='Hors délai')
    request(connection, oid, sid, lines=((PRODUCTS[0], 3),))  # a rejected return gives its units back


def test_product_not_in_the_parcel_cannot_be_returned(connection):
    oid, sid, _ = delivered(connection, lines=((PRODUCTS[0], 1),))
    refused(connection, 'exceeds the delivered quantity', lambda: request(connection, oid, sid, lines=((PRODUCTS[1], 1),)))


def test_lines_are_frozen_once_decided(connection):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid)
    status(connection, rid, 'APPROVED')
    refused(connection, 'frozen once the request is decided', lambda: connection.execute(
        'UPDATE inventory.return_items SET quantity=2 WHERE return_id=%s', (rid,)))
    refused(connection, 'frozen once the request is decided', lambda: connection.execute(
        'INSERT INTO inventory.return_items(return_id,product_id,quantity,unit_price_cents) VALUES(%s,%s,1,100)', (rid, PRODUCTS[1])))


@pytest.mark.parametrize('reached,target', [('REQUESTED', 'RECEIVED'), ('REQUESTED', 'REFUNDED'), ('APPROVED', 'REFUNDED')])
def test_steps_cannot_be_skipped(connection, reached, target):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid)
    if reached == 'APPROVED':
        status(connection, rid, 'APPROVED')
    refused(connection, 'Invalid return transition', lambda: connection.execute(
        "UPDATE inventory.returns SET status=%s, refund_cents=1, payment_refund_id='r', refunded_at=now() WHERE return_id=%s",
        (target, rid)))


def test_empty_return_cannot_be_approved(connection):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid, lines=())
    refused(connection, 'empty return', lambda: status(connection, rid, 'APPROVED'))


def test_reception_needs_a_disposition_for_every_line(connection):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid)
    status(connection, rid, 'APPROVED')
    refused(connection, 'needs a disposition', lambda: status(connection, rid, 'RECEIVED'))


def test_refund_cannot_exceed_the_returned_value(connection):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid, lines=((PRODUCTS[0], 1),))  # 1 x 100.00 EUR
    status(connection, rid, 'APPROVED')
    connection.execute("UPDATE inventory.return_items SET disposition='SCRAP' WHERE return_id=%s", (rid,))
    status(connection, rid, 'RECEIVED')
    refused(connection, 'cannot exceed the value', lambda: status(
        connection, rid, 'REFUNDED', refund_cents=10001, payment_refund_id='r'))


def test_refunded_and_rejected_returns_are_final(connection):
    oid, sid, _ = delivered(connection)
    rid = request(connection, oid, sid)
    status(connection, rid, 'APPROVED')
    connection.execute("UPDATE inventory.return_items SET disposition='RESTOCK' WHERE return_id=%s", (rid,))
    status(connection, rid, 'RECEIVED')
    status(connection, rid, 'REFUNDED', refund_cents=10000, payment_refund_id='r')
    refused(connection, 'refunded return is final', lambda: connection.execute(
        "UPDATE inventory.returns SET refund_error='x' WHERE return_id=%s", (rid,)))
    other = request(connection, oid, sid)
    with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
        status(connection, other, 'REJECTED')  # a rejection needs its reason
    status(connection, other, 'REJECTED', rejection_reason='Article utilisé')
    refused(connection, 'rejected return is final', lambda: status(connection, other, 'APPROVED'))
