"""Stock availability reads."""
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import stock


def check(items):
    result = []
    with transaction() as conn:
        for item in items:
            available = stock.available(conn, item.product_id, item.warehouse_id)
            result.append({'product_id': item.product_id, 'warehouse_id': item.warehouse_id,
                           'requested': item.quantity, 'available': available, 'sufficient': available >= item.quantity})
    return {'items': result}


def product(product_id):
    if product_id < 1:
        fail(422, 'INVALID_PRODUCT', 'Product ID must be positive')
    with transaction() as conn:
        return {'product_id': product_id, **stock.product_totals(conn, product_id)}


def product_warehouses(product_id):
    with transaction() as conn:
        return {'items': stock.product_by_warehouse(conn, product_id)}
