"""Stock under heavy demand through the real gateway (step 4).

Sold-out refusal before any order exists, Redis cache consistency with PostgreSQL, Redis outage fallback and
per-customer purchase limits. Reuses the Phase 4 development accounts and isolated test warehouses.
"""
import subprocess
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request, stock, wait_order

from data.seeds.phase2 import pg
from market_common.common import ROOT


def warehouse(c, units, product_id=1001):
    wid = request('POST', '/api/inventory/warehouses', c['tokens']['admin'],
        {'name': 'Step4 ' + str(uuid4()), 'city': 'Tests', 'capacity_units': 1000, 'classification': 'TEST'},
        expected=(201,)).json()['warehouse_id']
    request('POST', '/api/inventory/adjustments', c['tokens']['admin'],
            {'product_id': product_id, 'warehouse_id': wid, 'delta': units, 'reason': 'Step 4 verification'}, key=uuid4())
    return wid


def order(c, who, wid, product_id=1001, quantity=1, expected=(200, 201, 202)):
    body = {'items': [{'product_id': product_id, 'quantity': quantity}], 'warehouse_id': wid}
    return request('POST', '/api/orders', c['tokens'][who], body, key=uuid4(), expected=expected).json()


def cached_available(c, wid, product_id=1001):
    body = {'items': [{'product_id': product_id, 'quantity': 1}], 'warehouse_id': wid}
    return request('POST', '/api/orders/cart/validate', c['tokens']['customer'], body).json()['availability'][0]['available']


def orders_of(c, who):
    with pg() as conn:
        return conn.execute('SELECT count(*) AS n FROM orders.orders WHERE auth_user_id=%s',
                            (c['users'][who]['user_id'],)).fetchone()['n']


def redis(*arguments):
    subprocess.run(['docker', 'compose', *arguments, 'redis'], cwd=ROOT, check=True, capture_output=True)


def test_sold_out_product_is_refused_without_creating_an_order(commerce):
    wid = warehouse(commerce, 1)
    first = order(commerce, 'customer', wid)
    assert wait_order(commerce, first['order_id'], 'PAID')
    before = orders_of(commerce, 'other')
    refused = order(commerce, 'other', wid, expected=(409,))
    assert refused['error']['code'] == 'OUT_OF_STOCK'
    assert orders_of(commerce, 'other') == before  # no order, no Saga, nothing to compensate


def test_cache_follows_every_stock_change(commerce):
    wid = warehouse(commerce, 5)
    assert cached_available(commerce, wid) == 5
    paid = order(commerce, 'customer', wid, quantity=2)
    wait_order(commerce, paid['order_id'], 'PAID')
    assert cached_available(commerce, wid) == 3 == stock(commerce, warehouse=wid)['available']
    request('POST', '/api/inventory/adjustments', commerce['tokens']['admin'],
            {'product_id': 1001, 'warehouse_id': wid, 'delta': 4, 'reason': 'Restock'}, key=uuid4())
    assert cached_available(commerce, wid) == 7 == stock(commerce, warehouse=wid)['available']


def test_redis_outage_falls_back_to_postgres(commerce):
    wid = warehouse(commerce, 3)
    redis('stop')
    try:
        assert cached_available(commerce, wid) == 3
        paid = order(commerce, 'customer', wid)
        wait_order(commerce, paid['order_id'], 'PAID')
        assert cached_available(commerce, wid) == 2
    finally:
        redis('start')
    # Values written while Redis was down were never cached; readers rebuild them from PostgreSQL.
    assert stock(commerce, warehouse=wid)['available'] == 2


def test_purchase_limit_per_customer(commerce):
    now = datetime.now(UTC)
    request('POST', '/api/orders/purchase-limits', commerce['tokens']['customer'],
            {'product_id': 1002, 'max_quantity': 1, 'starts_at': now.isoformat(),
             'ends_at': (now + timedelta(hours=1)).isoformat()}, expected=(403,))
    created = request('POST', '/api/orders/purchase-limits', commerce['tokens']['admin'],
        {'product_id': 1002, 'max_quantity': 1, 'starts_at': (now - timedelta(minutes=1)).isoformat(),
         'ends_at': (now + timedelta(hours=1)).isoformat(), 'reason': 'Integration test'}, expected=(201,)).json()
    try:
        too_many = order(commerce, 'customer', commerce['warehouse'], product_id=1002, quantity=2, expected=(409,))
        assert too_many['error']['code'] == 'PURCHASE_LIMIT_EXCEEDED'
        first = order(commerce, 'customer', commerce['warehouse'], product_id=1002)
        wait_order(commerce, first['order_id'], 'PAID')
        again = order(commerce, 'customer', commerce['warehouse'], product_id=1002, expected=(409,))
        assert again['error']['code'] == 'PURCHASE_LIMIT_EXCEEDED'
        other = order(commerce, 'other', commerce['warehouse'], product_id=1002)  # the limit is per customer
        wait_order(commerce, other['order_id'], 'PAID')
    finally:
        request('POST', f"/api/orders/purchase-limits/{created['limit_id']}/deactivate", commerce['tokens']['admin'])
