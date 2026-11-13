"""SQL on inventory.stock."""


def available(conn, product_id, warehouse_id):
    row = conn.execute('SELECT quantity-reserved_quantity AS available FROM inventory.stock WHERE product_id=%s AND warehouse_id=%s',
                       (product_id, warehouse_id)).fetchone()
    return row['available'] if row else 0


def product_totals(conn, product_id):
    return conn.execute('''SELECT coalesce(sum(quantity),0) AS quantity,coalesce(sum(reserved_quantity),0) AS reserved_quantity,
            coalesce(sum(quantity-reserved_quantity),0) AS available FROM inventory.stock WHERE product_id=%s''', (product_id,)).fetchone()


def product_by_warehouse(conn, product_id):
    return conn.execute('''SELECT s.*,w.name,w.city,s.quantity-s.reserved_quantity AS available
            FROM inventory.stock s JOIN inventory.warehouses w USING(warehouse_id) WHERE product_id=%s ORDER BY warehouse_id''', (product_id,)).fetchall()


def ensure_row(conn, product_id, warehouse_id):
    conn.execute('''INSERT INTO inventory.stock(product_id,warehouse_id,quantity) VALUES(%s,%s,0)
            ON CONFLICT(product_id,warehouse_id) DO NOTHING''', (product_id, warehouse_id))


def add_quantity(conn, product_id, warehouse_id, delta):
    conn.execute('UPDATE inventory.stock SET quantity=quantity+%s WHERE product_id=%s AND warehouse_id=%s',
                 (delta, product_id, warehouse_id))
