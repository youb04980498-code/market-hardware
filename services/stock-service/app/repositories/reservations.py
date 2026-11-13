"""SQL on inventory.reservations. inventory.create_reservation() moves reserved quantities atomically."""
from ..models.stock import ReservationRow


def order_lock(conn, order_id):
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (order_id,))


def find_line(conn, order_id, product_id, warehouse_id) -> ReservationRow | None:
    return conn.execute('''SELECT * FROM inventory.reservations
                WHERE order_id=%s AND product_id=%s AND warehouse_id=%s''',
                (order_id, product_id, warehouse_id)).fetchone()


def create(conn, order_id, product_id, warehouse_id, quantity) -> ReservationRow:
    return conn.execute('SELECT * FROM inventory.create_reservation(%s,%s,%s,%s)',
                (order_id, product_id, warehouse_id, quantity)).fetchone()


def set_expiry(conn, reservation_id, expires_at) -> ReservationRow:
    return conn.execute('UPDATE inventory.reservations SET expires_at=%s WHERE reservation_id=%s RETURNING *',
                    (expires_at, reservation_id)).fetchone()


def order_warehouses(conn, order_id):
    return conn.execute('SELECT DISTINCT warehouse_id FROM inventory.reservations WHERE order_id=%s ORDER BY warehouse_id', (order_id,)).fetchall()


def lock_order(conn, order_id) -> list[ReservationRow]:
    return conn.execute('SELECT * FROM inventory.reservations WHERE order_id=%s ORDER BY reservation_id FOR UPDATE', (order_id,)).fetchall()


def set_status(conn, reservation_id, status):
    conn.execute('UPDATE inventory.reservations SET status=%s WHERE reservation_id=%s', (status, reservation_id))


def for_order(conn, order_id) -> list[ReservationRow]:
    return conn.execute('SELECT * FROM inventory.reservations WHERE order_id=%s ORDER BY reservation_id', (order_id,)).fetchall()


def by_id(conn, reservation_id) -> ReservationRow | None:
    return conn.execute('SELECT * FROM inventory.reservations WHERE reservation_id=%s', (reservation_id,)).fetchone()


def expired_active(conn) -> list[ReservationRow]:
    return conn.execute("SELECT * FROM inventory.reservations WHERE status='ACTIVE' AND expires_at<now() LIMIT 100").fetchall()


def release_if_expired(conn, reservation_id) -> int:
    return conn.execute("UPDATE inventory.reservations SET status='RELEASED' WHERE reservation_id=%s AND status='ACTIVE' AND expires_at<now()", (reservation_id,)).rowcount
