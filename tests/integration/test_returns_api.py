"""Product returns through the real gateway (step 9): request, decision, reception with restock, refund.

Two partial returns of one delivered order: the first refunds one unit and keeps the order DELIVERED; the second
returns the rest, the payment becomes REFUNDED and Orders follows. Development accounts, isolated TEST warehouse.
"""
from uuid import uuid4

from test_logistics_api import PATH, advance, hold, tracking
from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request, stock, wait_order


def delivered_order(c, quantity=2):
    wid = request('POST', '/api/inventory/warehouses', c['tokens']['admin'],
                  {'name': 'Step9 ' + str(uuid4()), 'city': 'Tests', 'capacity_units': 1000, 'classification': 'TEST'},
                  expected=(201,)).json()['warehouse_id']
    request('POST', '/api/inventory/adjustments', c['tokens']['admin'],
            {'product_id': 1001, 'warehouse_id': wid, 'delta': 10, 'reason': 'Step 9 verification'}, key=uuid4())
    body = {'items': [{'product_id': 1001, 'quantity': quantity}], 'warehouse_id': wid}
    oid = request('POST', '/api/orders', c['tokens']['customer'], body, key=uuid4(), expected=(200, 201, 202)).json()['order_id']
    wait_order(c, oid, 'PAID')
    sid = tracking(c, oid)['shipments'][0]['shipment_id']
    hold(sid)
    advance(c, sid, 'PICKING')
    request('POST', f'/api/inventory/shipments/{sid}/pick', c['tokens']['admin'])
    for status in PATH[2:]:
        advance(c, sid, status)
    assert wait_order(c, oid, 'DELIVERED')
    return oid, wid


def ask(c, oid, quantity, who='customer', expected=(201,)):
    return request('POST', '/api/inventory/returns', c['tokens'][who],
                   {'order_id': oid, 'reason': 'Ne correspond pas à mon besoin',
                    'items': [{'product_id': 1001, 'quantity': quantity}]}, expected=expected).json()


def process(c, rid, disposition='RESTOCK'):
    request('POST', f'/api/inventory/returns/{rid}/decision', c['tokens']['admin'], {'approve': True})
    request('POST', f'/api/inventory/returns/{rid}/reception', c['tokens']['admin'],
            {'lines': [{'product_id': 1001, 'disposition': disposition}]})
    return request('POST', f'/api/inventory/returns/{rid}/refund', c['tokens']['admin']).json()


def payment_of(c, oid):
    order = request('GET', f'/api/orders/{oid}', c['tokens']['admin']).json()
    return request('GET', f"/api/payments/{order['saga']['payment_id']}", c['tokens']['admin']).json(), order


def test_two_partial_returns_refund_the_order_and_restock(commerce):
    oid, wid = delivered_order(commerce)
    before = stock(commerce, warehouse=wid)['quantity']
    assert ask(commerce, oid, 1, who='other', expected=(404,))['error']['code'] == 'NOT_FOUND'
    assert ask(commerce, oid, 3, expected=(409,))['error']['code'] == 'RETURN_QUANTITY_EXCEEDED'
    first = ask(commerce, oid, 1)['returns'][0]
    request('POST', f"/api/inventory/returns/{first['return_id']}/decision", commerce['tokens']['customer'],
            {'approve': True}, expected=(403,))
    refunded = process(commerce, first['return_id'])
    assert refunded['status'] == 'REFUNDED' and refunded['refund_cents'] > 0
    assert stock(commerce, warehouse=wid)['quantity'] == before + 1
    payment, order = payment_of(commerce, oid)
    assert payment['status'] == 'SUCCEEDED' and order['status'] == 'DELIVERED'  # partial refund
    again = request('POST', f"/api/inventory/returns/{first['return_id']}/refund", commerce['tokens']['admin'],
                    expected=(409,)).json()
    assert again['error']['code'] == 'INVALID_RETURN_TRANSITION'  # never refunded twice

    second = ask(commerce, oid, 1)['returns'][0]
    final = process(commerce, second['return_id'], disposition='SCRAP')
    assert final['refund_cents'] + refunded['refund_cents'] == order['total_cents']
    assert stock(commerce, warehouse=wid)['quantity'] == before + 1  # scrapped: not restocked
    payment, _ = payment_of(commerce, oid)
    assert payment['status'] == 'REFUNDED'
    assert wait_order(commerce, oid, 'REFUNDED')
    assert ask(commerce, oid, 1, expected=(409,))['error']['code'] == 'RETURN_QUANTITY_EXCEEDED'
    listed = request('GET', f'/api/inventory/returns/order/{oid}', commerce['tokens']['customer']).json()
    assert [r['status'] for r in listed['returns']] == ['REFUNDED', 'REFUNDED']


def test_a_rejected_return_needs_a_reason_and_gives_the_units_back(commerce):
    oid, _ = delivered_order(commerce, quantity=1)
    rid = ask(commerce, oid, 1)['returns'][0]['return_id']
    assert request('POST', f'/api/inventory/returns/{rid}/decision', commerce['tokens']['admin'], {'approve': False},
                   expected=(422,)).json()['error']['code'] == 'REJECTION_REASON_REQUIRED'
    rejected = request('POST', f'/api/inventory/returns/{rid}/decision', commerce['tokens']['admin'],
                       {'approve': False, 'rejection_reason': 'Article utilisé'}).json()
    assert rejected['status'] == 'REJECTED'
    assert ask(commerce, oid, 1)['returns'][0]['status'] == 'REQUESTED'  # the rejected unit can be asked again
