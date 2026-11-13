"""SQL on inventory.adjustments (idempotent manual stock corrections)."""
from ..models.stock import AdjustmentRow


def key_lock(conn, key):
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (key,))


def by_id(conn, adjustment_id) -> AdjustmentRow | None:
    return conn.execute('SELECT * FROM inventory.adjustments WHERE adjustment_id=%s', (adjustment_id,)).fetchone()


def insert(conn, adjustment_id, request_hash, product_id, warehouse_id, delta, reason) -> AdjustmentRow:
    return conn.execute('''INSERT INTO inventory.adjustments(adjustment_id,request_hash,product_id,warehouse_id,delta,reason)
            VALUES(%s,%s,%s,%s,%s,%s) RETURNING *''',
            (adjustment_id, request_hash, product_id, warehouse_id, delta, reason)).fetchone()
