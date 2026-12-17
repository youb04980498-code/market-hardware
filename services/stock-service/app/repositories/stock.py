"""SQL on inventory.stock."""


def product_totals(conn, product_id, operational_only=True):
    return conn.execute('''SELECT coalesce(sum(s.quantity),0) AS quantity,coalesce(sum(s.reserved_quantity),0) AS reserved_quantity,
            coalesce(sum(s.quantity-s.reserved_quantity),0) AS available
            FROM inventory.stock s JOIN inventory.warehouses w USING(warehouse_id)
            WHERE s.product_id=%s AND (NOT %s OR w.classification='OPERATIONAL')''', (product_id, operational_only)).fetchone()


def product_by_warehouse(conn, product_id, operational_only=True):
    """Stock per warehouse. Customers see OPERATIONAL warehouses only; staff tools (demo scripts) also read TEST ones."""
    return conn.execute('''SELECT s.*,w.name,w.city,s.quantity-s.reserved_quantity AS available
            FROM inventory.stock s JOIN inventory.warehouses w USING(warehouse_id)
            WHERE product_id=%s AND (NOT %s OR w.classification='OPERATIONAL') ORDER BY warehouse_id''',
            (product_id, operational_only)).fetchall()


def available_in_operational_warehouses(conn, product_ids):
    """Sellable units per product and OPERATIONAL warehouse (step 22: PC builder candidates, one query)."""
    return conn.execute('''SELECT s.product_id, s.warehouse_id, w.name, w.city, s.quantity-s.reserved_quantity AS available
            FROM inventory.stock s JOIN inventory.warehouses w USING(warehouse_id)
            WHERE s.product_id = ANY(%s) AND w.classification='OPERATIONAL' AND s.quantity-s.reserved_quantity > 0
            ORDER BY s.product_id, s.warehouse_id''', (list(product_ids),)).fetchall()


def ensure_row(conn, product_id, warehouse_id):
    conn.execute('''INSERT INTO inventory.stock(product_id,warehouse_id,quantity) VALUES(%s,%s,0)
            ON CONFLICT(product_id,warehouse_id) DO NOTHING''', (product_id, warehouse_id))


def add_quantity(conn, product_id, warehouse_id, delta):
    conn.execute('UPDATE inventory.stock SET quantity=quantity+%s WHERE product_id=%s AND warehouse_id=%s',
                 (delta, product_id, warehouse_id))
