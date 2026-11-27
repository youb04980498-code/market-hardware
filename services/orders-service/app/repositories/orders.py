"""SQL on orders.orders, orders.order_items and orders.customers."""
from ..models.order import OrderItemRow, OrderRow


def by_id(conn, order_id) -> OrderRow | None:
    return conn.execute('SELECT * FROM orders.orders WHERE order_id=%s', (order_id,)).fetchone()


def items(conn, order_id) -> list[OrderItemRow]:
    return conn.execute('SELECT * FROM orders.order_items WHERE order_id=%s ORDER BY order_item_id', (order_id,)).fetchall()


def lock_status(conn, order_id):
    return conn.execute('SELECT status FROM orders.orders WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()


def set_status(conn, order_id, status):
    conn.execute('UPDATE orders.orders SET status=%s WHERE order_id=%s', (status, order_id))


def mark_refunded(conn, order_id):
    conn.execute("UPDATE orders.orders SET status='REFUNDED' WHERE order_id=%s AND status IN ('PAID','SHIPPED','DELIVERED','STOCK_RESERVED')", (order_id,))


def contact(conn, order_id):
    """The customer's name and e-mail for one order (step 21: confirmation e-mail sent by Payments)."""
    return conn.execute('''SELECT c.first_name, c.last_name, c.email FROM orders.orders o
                JOIN orders.customers c USING(customer_id) WHERE o.order_id=%s''', (order_id,)).fetchone()


def upsert_customer(conn, user):
    return conn.execute('''INSERT INTO orders.customers(auth_user_id,first_name,last_name,email)
                VALUES(%s,%s,%s,%s) ON CONFLICT(auth_user_id) DO UPDATE SET auth_user_id=excluded.auth_user_id RETURNING customer_id''',
                (user['user_id'], user['first_name'], user['last_name'], user['email'])).fetchone()['customer_id']


def insert_pending(conn, customer_id, auth_user_id, checkout_key, total_cents, currency, discount_cents=0,
                   shipping_cents=0) -> int:
    return conn.execute('''INSERT INTO orders.orders(customer_id,auth_user_id,checkout_key,status,total_cents,currency,
                discount_cents,shipping_cents) VALUES(%s,%s,%s,'PENDING',%s,%s,%s,%s) RETURNING order_id''',
                (customer_id, auth_user_id, checkout_key, total_cents, currency, discount_cents,
                 shipping_cents)).fetchone()['order_id']


def insert_item(conn, order_id, line):
    conn.execute('''INSERT INTO orders.order_items(order_id,product_id,quantity,unit_price_cents,sku,product_name,currency,publication_version,warehouse_id)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)''', (order_id, *[line[k] for k in ['product_id', 'quantity', 'unit_price_cents', 'sku', 'product_name', 'currency', 'publication_version', 'warehouse_id']]))


def page(conn, auth_user_id, page_size, offset):
    """auth_user_id=None lists every customer (staff view)."""
    where = 'true' if auth_user_id is None else 'auth_user_id=%s'
    args = () if auth_user_id is None else (auth_user_id,)
    total = conn.execute(f'SELECT count(*) AS n FROM orders.orders WHERE {where}', args).fetchone()['n']
    rows = conn.execute(f'SELECT * FROM orders.orders WHERE {where} ORDER BY order_id DESC LIMIT %s OFFSET %s', (*args, page_size, offset)).fetchall()
    return total, rows
