"""Explicit column lists are also the source reader's exact grant surface."""
import hashlib
import hmac
import json

import httpx

from market_analytics.config import connect, env

COLUMNS = {
    'orders': ('orders.orders', 'order_id,customer_id,status,total_cents,currency,created_at,updated_at,discount_cents,shipping_cents'),
    'order_lines': ('orders.order_items', 'order_item_id,order_id,product_id,quantity,unit_price_cents,product_name,warehouse_id,publication_version'),
    'customers': ('orders.customers', 'customer_id,created_at'),
    'payments': ('payments.payments', 'payment_id,order_id,amount_cents,status,currency,created_at'),
    'refunds': ('payments.refunds', 'refund_id,payment_id,amount_cents,status,created_at'),
    'inventory': ('inventory.stock', 'product_id,warehouse_id,quantity,reserved_quantity,updated_at'),
    'warehouses': ('inventory.warehouses', 'warehouse_id,name,city,capacity_units'),
    'warehouse_metadata': ('inventory.warehouses', 'warehouse_id,classification'),
    'promo_redemptions': ('orders.promo_redemptions', 'redemption_id,order_id,code_id,discount_cents,status,created_at'),
    'promo_codes': ('orders.promo_codes', 'code_id,code,kind,value'),
}
TRANSFORM_VERSION = 'step5b-shipping-fees-v1'


def customer_key(identifier):
    return hmac.new(env()['ANALYTICS_PSEUDONYM_KEY'].encode(), str(identifier).encode(), hashlib.sha256).hexdigest()


CATALOG_PAGE_SIZE = 100   # catalogue maximum page size
CATALOG_MAX_PAGES = 200   # 20 000 products: a guard against a catalogue that never says it is done


def catalog_classification(post=None):
    """Every published product's category, page by page (step 13c).

    Formerly only the first page (100 products) was read: sales of every other product were
    classified UNKNOWN (5.91 % of net revenue classified, data contract analytics.release)."""
    c = env()
    url = c.get('ANALYTICS_CATALOG_URL', 'http://127.0.0.1:8080/graphql')
    post = post or (lambda body: httpx.post(url, json=body, timeout=10, trust_env=False))
    items = []
    for page in range(1, CATALOG_MAX_PAGES + 1):
        response = post({'query': 'query($p:Int!,$s:Int!){products(page:$p,pageSize:$s){items{productId name '
                                  'category publicationVersion} hasNext}}',
                         'variables': {'p': page, 's': CATALOG_PAGE_SIZE}})
        response.raise_for_status()
        result = response.json()
        if result.get('errors'):
            raise RuntimeError('CATALOG_CLASSIFICATION_UNAVAILABLE')
        listing = result['data']['products']
        items.extend(listing['items'])
        if not listing['hasNext']:
            return items
    raise RuntimeError('CATALOG_CLASSIFICATION_TOO_MANY_PAGES')


def capture():
    with connect('reader') as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        boundary = conn.execute('SELECT transaction_timestamp() AS cutoff,txid_current_snapshot()::text AS boundary').fetchone()
        data = {}
        for name, (table, columns) in COLUMNS.items():
            data[name] = conn.execute(f'SELECT {columns} FROM {table} ORDER BY 1,2').fetchall()
    for name in ('customers', 'orders'):
        for row in data[name]:
            row['customer_key'] = customer_key(row.pop('customer_id'))
    # Classification is a labelled current projection, not a frozen historical category.
    data['classification'] = sorted(catalog_classification(), key=lambda r: int(r['productId']))
    if any(row['currency'] != 'EUR' for name in ('orders', 'payments') for row in data[name]):
        raise RuntimeError('UNSUPPORTED_SOURCE_CURRENCY')
    if any(row['quantity'] < row['reserved_quantity'] or row['reserved_quantity'] < 0 for row in data['inventory']):
        raise RuntimeError('INVALID_SOURCE_STOCK')
    orders = {row['order_id']: row for row in data['orders']}
    line_totals = {}
    for row in data['order_lines']:
        line_totals[row['order_id']] = line_totals.get(row['order_id'], 0) + row['quantity'] * row['unit_price_cents']
    # Order total = its lines minus the redeemed promotion discount plus the shipping fee (migrations 016, 023).
    if any(line_totals.get(identifier, 0) - row['discount_cents'] + row['shipping_cents'] != row['total_cents']
           for identifier, row in orders.items()):
        raise RuntimeError('SOURCE_ORDER_LINE_TOTAL_MISMATCH')
    captured = set()
    for row in data['payments']:
        if row['order_id'] not in orders or row['amount_cents'] != orders[row['order_id']]['total_cents']:
            raise RuntimeError('SOURCE_PAYMENT_ORDER_MISMATCH')
        if row['status'] in ('SUCCEEDED', 'REFUNDED'):
            if row['order_id'] in captured:
                raise RuntimeError('MULTIPLE_SOURCE_CAPTURES')
            captured.add(row['order_id'])
    data, release_id = normalise(data)
    return data, boundary, release_id


def normalise(data):
    """JSON-normalised copy of the snapshot and its release id, one table at a time (step 12c).

    The release id hashes exactly the bytes of json.dumps(data, sort_keys=True, default=str,
    separators=(',', ':')) -- the same id as before -- without building that whole string, nor a
    second full copy of the snapshot, in memory (the cause of the out-of-memory at volume)."""
    digest = hashlib.sha256(TRANSFORM_VERSION.encode())
    digest.update(b'{')
    for index, name in enumerate(sorted(data)):
        encoded = json.dumps(data[name], sort_keys=True, default=str, separators=(',', ':'))
        digest.update(((',' if index else '') + json.dumps(name) + ':' + encoded).encode())
        data[name] = json.loads(encoded)
        del encoded
    digest.update(b'}')
    return data, digest.hexdigest()
