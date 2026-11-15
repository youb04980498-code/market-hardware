"""SQL on orders.purchase_limits. Enforcement lives in the order-line trigger of migration 017."""


def insert(conn, body):
    return conn.execute('''INSERT INTO orders.purchase_limits(product_id,max_quantity,starts_at,ends_at,reason)
        VALUES(%s,%s,%s,%s,%s) RETURNING *''', (body.product_id, body.max_quantity, body.starts_at, body.ends_at,
                                             body.reason)).fetchone()


def deactivate(conn, limit_id):
    return conn.execute('UPDATE orders.purchase_limits SET active=false WHERE limit_id=%s RETURNING *', (limit_id,)).fetchone()


def listing(conn):
    return conn.execute('SELECT * FROM orders.purchase_limits ORDER BY active DESC,starts_at DESC,limit_id DESC LIMIT 500').fetchall()
