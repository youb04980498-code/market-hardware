"""SQL on the logistics tables of the inventory schema (migration 018). Rules live in the database."""


def open_for_order(conn, order_id, carrier_code, first_step_at) -> list[dict]:
    """One parcel per warehouse holding committed (paid) reservations of the order. Idempotent."""
    created = conn.execute('''INSERT INTO inventory.shipments(order_id,warehouse_id,carrier_id,next_step_at)
        SELECT DISTINCT r.order_id, r.warehouse_id, c.carrier_id, %s::timestamptz
          FROM inventory.reservations r JOIN inventory.carriers c ON c.code=%s AND c.active
         WHERE r.order_id=%s AND r.status='COMMITTED'
         ORDER BY r.warehouse_id
        ON CONFLICT (order_id,warehouse_id) DO NOTHING RETURNING *''', (first_step_at, carrier_code, order_id)).fetchall()
    # Lines of every parcel still open for picking, including a line committed after its parcel was opened.
    conn.execute('''INSERT INTO inventory.shipment_items(shipment_id,product_id,quantity)
        SELECT s.shipment_id, r.product_id, r.quantity
          FROM inventory.reservations r
          JOIN inventory.shipments s ON s.order_id=r.order_id AND s.warehouse_id=r.warehouse_id
         WHERE r.order_id=%s AND r.status='COMMITTED' AND s.status IN ('PENDING','PICKING')
         ORDER BY s.shipment_id, r.product_id
        ON CONFLICT (shipment_id,product_id) DO NOTHING''', (order_id,))
    return created


SHIPMENT = '''SELECT s.*, c.code AS carrier_code, c.name AS carrier_name, c.service_level, c.transit_days, c.failure_rate,
    w.name AS warehouse_name, w.city AS warehouse_city
    FROM inventory.shipments s JOIN inventory.carriers c USING (carrier_id) JOIN inventory.warehouses w USING (warehouse_id)'''


def lock(conn, shipment_id):
    return conn.execute(SHIPMENT + ' WHERE s.shipment_id=%s FOR UPDATE OF s', (shipment_id,)).fetchone()


def next_due(conn):
    return conn.execute(SHIPMENT + ''' WHERE s.next_step_at IS NOT NULL AND s.next_step_at<=now()
        ORDER BY s.next_step_at FOR UPDATE OF s SKIP LOCKED LIMIT 1''').fetchone()


def by_id(conn, shipment_id):
    return conn.execute(SHIPMENT + ' WHERE s.shipment_id=%s', (shipment_id,)).fetchone()


def for_order(conn, order_id) -> list[dict]:
    return conn.execute(SHIPMENT + ' WHERE s.order_id=%s ORDER BY s.shipment_id', (order_id,)).fetchall()


def page(conn, status, warehouse_id, before_id, limit, include_test=True) -> list[dict]:
    return conn.execute(SHIPMENT + ''' WHERE (%(status)s::text IS NULL OR s.status=%(status)s)
        AND (%(warehouse)s::bigint IS NULL OR s.warehouse_id=%(warehouse)s)
        AND (%(before)s::bigint IS NULL OR s.shipment_id<%(before)s)
        AND (%(include_test)s OR w.classification <> 'TEST')
        ORDER BY s.shipment_id DESC LIMIT %(limit)s''',
        {'status': status, 'warehouse': warehouse_id, 'before': before_id, 'limit': limit,
         'include_test': include_test}).fetchall()


OPEN_COUNTS = '''SELECT status, count(*) AS n FROM inventory.shipments
    WHERE status NOT IN ('DELIVERED','RETURNED','CANCELLED')
      AND (%(include_test)s OR warehouse_id IN (SELECT warehouse_id FROM inventory.warehouses WHERE classification <> 'TEST'))
    GROUP BY status'''


def open_counts(conn, include_test=False) -> dict:
    """Parcels still in progress by status (partial index of migration 019; finished ones are history)."""
    return {r['status']: r['n'] for r in conn.execute(OPEN_COUNTS, {'include_test': include_test}).fetchall()}


def items(conn, shipment_id) -> list[dict]:
    return conn.execute('''SELECT i.product_id, i.quantity, t.task_id, t.status AS picking_status, t.picked_at
        FROM inventory.shipment_items i LEFT JOIN inventory.picking_tasks t USING (shipment_id, product_id)
        WHERE i.shipment_id=%s ORDER BY i.product_id''', (shipment_id,)).fetchall()


def events(conn, shipment_id) -> list[dict]:
    return conn.execute('''SELECT status, occurred_at, location, detail FROM inventory.shipment_events
        WHERE shipment_id=%s ORDER BY occurred_at, event_id''', (shipment_id,)).fetchall()


def pick(conn, shipment_id, product_id=None) -> int:
    return conn.execute('''UPDATE inventory.picking_tasks SET status='PICKED'
        WHERE shipment_id=%s AND status='OPEN' AND (%s::bigint IS NULL OR product_id=%s)''',
        (shipment_id, product_id, product_id)).rowcount


def track(conn, location, detail):
    """Read by the tracking trigger for the event written with the next status change."""
    conn.execute("SELECT set_config('market.tracking_location',%s,true), set_config('market.tracking_detail',%s,true)",
                 (location, detail))


def move(conn, shipment_id, status, next_step_at, tracking_number=None):
    return conn.execute('''UPDATE inventory.shipments SET status=%s, next_step_at=%s,
        tracking_number=coalesce(tracking_number,%s) WHERE shipment_id=%s RETURNING *''',
        (status, next_step_at, tracking_number, shipment_id)).fetchone()


def reschedule(conn, shipment_id, next_step_at):
    conn.execute('UPDATE inventory.shipments SET next_step_at=%s WHERE shipment_id=%s', (next_step_at, shipment_id))


def pending_sync(conn, limit, shipment_id=None) -> list[dict]:
    return conn.execute('''SELECT shipment_id, order_id, order_sync FROM inventory.shipments
        WHERE order_sync IS NOT NULL AND (%s::bigint IS NULL OR shipment_id=%s) ORDER BY shipment_id LIMIT %s''',
        (shipment_id, shipment_id, limit)).fetchall()


def park(conn, shipment_id):
    """Takes a parcel the database refuses to move out of the simulated schedule: the staff takes over."""
    conn.execute('UPDATE inventory.shipments SET next_step_at=NULL WHERE shipment_id=%s', (shipment_id,))


def synced(conn, shipment_id, status, error=None):
    """Clears the pending order status only if no newer one was recorded in between."""
    conn.execute('''UPDATE inventory.shipments SET order_sync=NULL, order_sync_error=%s
        WHERE shipment_id=%s AND order_sync=%s''', (error, shipment_id, status))
