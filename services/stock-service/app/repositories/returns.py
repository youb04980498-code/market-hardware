"""SQL on inventory.returns and inventory.return_items (migration 022). The rules live in the database."""

RETURN = '''SELECT r.*, s.warehouse_id, s.delivered_at, w.name AS warehouse_name
    FROM inventory.returns r JOIN inventory.shipments s USING (shipment_id) JOIN inventory.warehouses w ON w.warehouse_id = s.warehouse_id'''


def parcels_of(conn, order_id) -> dict[int, list[int]]:
    """Product id -> parcels of the order holding it (one per warehouse in practice)."""
    found: dict[int, list[int]] = {}
    for row in conn.execute('''SELECT i.product_id, s.shipment_id FROM inventory.shipments s
            JOIN inventory.shipment_items i USING (shipment_id) WHERE s.order_id=%s ORDER BY s.shipment_id''', (order_id,)):
        found.setdefault(row['product_id'], []).append(row['shipment_id'])
    return found


def insert(conn, shipment_id, order_id, user_id, reason) -> int:
    return conn.execute('''INSERT INTO inventory.returns(shipment_id,order_id,user_id,reason) VALUES(%s,%s,%s,%s)
        RETURNING return_id''', (shipment_id, order_id, user_id, reason)).fetchone()['return_id']


def add_line(conn, return_id, product_id, quantity, unit_price_cents):
    conn.execute('INSERT INTO inventory.return_items(return_id,product_id,quantity,unit_price_cents) VALUES(%s,%s,%s,%s)',
                 (return_id, product_id, quantity, unit_price_cents))


def lock(conn, return_id):
    return conn.execute(RETURN + ' WHERE r.return_id=%s FOR UPDATE OF r', (return_id,)).fetchone()


def by_id(conn, return_id):
    return conn.execute(RETURN + ' WHERE r.return_id=%s', (return_id,)).fetchone()


def for_order(conn, order_id) -> list[dict]:
    return conn.execute(RETURN + ' WHERE r.order_id=%s ORDER BY r.return_id', (order_id,)).fetchall()


def page(conn, status, limit) -> list[dict]:
    return conn.execute(RETURN + ''' WHERE (%(status)s::text IS NULL OR r.status=%(status)s)
        ORDER BY r.return_id DESC LIMIT %(limit)s''', {'status': status, 'limit': limit}).fetchall()


def open_counts(conn) -> dict:
    return {r['status']: r['n'] for r in conn.execute('''SELECT status, count(*) AS n FROM inventory.returns
        WHERE status IN ('REQUESTED','APPROVED','RECEIVED') GROUP BY status''')}


def lines(conn, return_id) -> list[dict]:
    return conn.execute('''SELECT product_id, quantity, unit_price_cents, disposition FROM inventory.return_items
        WHERE return_id=%s ORDER BY product_id''', (return_id,)).fetchall()


def set_status(conn, return_id, status, **fields):
    assignments = ', '.join(['status=%s'] + [f'{k}=%s' for k in fields])
    conn.execute(f'UPDATE inventory.returns SET {assignments} WHERE return_id=%s', (status, *fields.values(), return_id))


def set_disposition(conn, return_id, product_id, disposition) -> int:
    return conn.execute('UPDATE inventory.return_items SET disposition=%s WHERE return_id=%s AND product_id=%s',
                        (disposition, return_id, product_id)).rowcount


def completes_order(conn, order_id, return_id) -> bool:
    """Every unit of every parcel of the order is delivered and covered by a non-rejected return, and no other
    return refunded the shipping fee yet (the database re-checks it, migration 024)."""
    row = conn.execute('''SELECT
          (SELECT count(*) FILTER (WHERE status <> 'DELIVERED') FROM inventory.shipments WHERE order_id=%(o)s) AS open_parcels,
          (SELECT coalesce(sum(i.quantity), 0) FROM inventory.shipment_items i JOIN inventory.shipments s USING (shipment_id)
            WHERE s.order_id=%(o)s) AS shipped,
          (SELECT coalesce(sum(ri.quantity), 0) FROM inventory.return_items ri JOIN inventory.returns r USING (return_id)
            WHERE r.order_id=%(o)s AND r.status <> 'REJECTED') AS returned,
          EXISTS (SELECT 1 FROM inventory.returns WHERE order_id=%(o)s AND return_id <> %(r)s
            AND shipping_refund_cents > 0) AS already''', {'o': order_id, 'r': return_id}).fetchone()
    return row['open_parcels'] == 0 and row['returned'] >= row['shipped'] > 0 and not row['already']


def record_refund_error(conn, return_id, error):
    conn.execute('UPDATE inventory.returns SET refund_error=%s WHERE return_id=%s', (error, return_id))
