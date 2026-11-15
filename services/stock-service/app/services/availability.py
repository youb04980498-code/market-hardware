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


def product(product_id):
    if product_id < 1:
        fail(422, 'INVALID_PRODUCT', 'Product ID must be positive')
    with transaction() as conn:
        return {'product_id': product_id, **stock.product_totals(conn, product_id)}


def product_warehouses(product_id):
    with transaction() as conn:
        return {'items': stock.product_by_warehouse(conn, product_id)}
