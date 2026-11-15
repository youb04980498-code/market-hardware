"""Idempotent stock adjustments, published as inventory.stock_changed through the outbox."""
from market_common.common import event, fingerprint

from ..core import cache
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import adjustments, stock, warehouses


def adjust(body, idempotency_key):
    payload_hash = fingerprint(body.model_dump())
    pair = [(body.product_id, body.warehouse_id)]
    try:
        return record(body, idempotency_key, payload_hash, pair)
    except Exception:
        cache.forget(pair)
        raise


def record(body, idempotency_key, payload_hash, pair):
    with transaction(str(idempotency_key)) as conn:
        adjustments.key_lock(conn, str(idempotency_key))
        existing = adjustments.by_id(conn, idempotency_key)
        if existing:
            if existing['request_hash'] != payload_hash:
                fail(409, 'IDEMPOTENCY_CONFLICT', 'Idempotency key identifies another adjustment')
            return existing
        if not warehouses.lock(conn, body.warehouse_id):
            fail(404, 'WAREHOUSE_NOT_FOUND', 'Warehouse not found')
        stock.ensure_row(conn, body.product_id, body.warehouse_id)
        stock.add_quantity(conn, body.product_id, body.warehouse_id, body.delta)
        row = adjustments.insert(conn, idempotency_key, payload_hash, body.product_id, body.warehouse_id, body.delta, body.reason)
        event(conn, 'inventory', 'inventory.stock_changed', 'product', body.product_id,
              {'product_id': body.product_id, 'warehouse_id': body.warehouse_id, 'delta': body.delta}, str(idempotency_key))
        cache.publish(conn, pair)
        return row
