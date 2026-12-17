"""Stock availability reads."""
from ..core import cache
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import stock


def check(items):
    """Served from the Redis availability cache, PostgreSQL for misses (core/cache.py)."""
    with transaction() as conn:
        available = cache.read(conn, [(item.product_id, item.warehouse_id) for item in items])
    return {'items': [{'product_id': item.product_id, 'warehouse_id': item.warehouse_id, 'requested': item.quantity,
                       'available': available[(item.product_id, item.warehouse_id)],
                       'sufficient': available[(item.product_id, item.warehouse_id)] >= item.quantity} for item in items]}


def operational_stock(product_ids):
    """Step 22: stock of many products in the OPERATIONAL warehouses, read once from PostgreSQL (the reference)."""
    with transaction() as conn:
        rows = stock.available_in_operational_warehouses(conn, sorted(set(product_ids)))
        checked_at = conn.execute('SELECT now() AS at').fetchone()['at']
    return {'checked_at': checked_at, 'items': rows}


def product(product_id, operational_only=True):
    if product_id < 1:
        fail(422, 'INVALID_PRODUCT', 'Product ID must be positive')
    with transaction() as conn:
        return {'product_id': product_id, **stock.product_totals(conn, product_id, operational_only)}


def product_warehouses(product_id, operational_only=True):
    with transaction() as conn:
        return {'items': stock.product_by_warehouse(conn, product_id, operational_only)}
