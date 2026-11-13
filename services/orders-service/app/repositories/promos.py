"""SQL on orders.promo_codes, orders.promo_code_targets and orders.promo_redemptions.

Usage limits, validity windows and the release on failure are enforced by migration 016 triggers;
the service only inserts a redemption and maps the database refusal to an API error.
"""


def by_code(conn, code):
    return conn.execute('SELECT * FROM orders.promo_codes WHERE code=%s', (code,)).fetchone()


def targets(conn, code_id):
    return conn.execute('SELECT product_id,category FROM orders.promo_code_targets WHERE code_id=%s ORDER BY target_id',
                        (code_id,)).fetchall()


def active_use(conn, code_id, auth_user_id):
    return conn.execute('''SELECT 1 FROM orders.promo_redemptions r JOIN orders.customers c USING(customer_id)
        WHERE r.code_id=%s AND c.auth_user_id=%s AND r.status='ACTIVE' ''', (code_id, auth_user_id)).fetchone() is not None


def redeem(conn, code_id, order_id, customer_id, discount_cents):
    conn.execute('INSERT INTO orders.promo_redemptions(code_id,order_id,customer_id,discount_cents) VALUES(%s,%s,%s,%s)',
                 (code_id, order_id, customer_id, discount_cents))


def for_order(conn, order_id):
    return conn.execute('''SELECT c.code,r.discount_cents,r.status FROM orders.promo_redemptions r
        JOIN orders.promo_codes c USING(code_id) WHERE r.order_id=%s''', (order_id,)).fetchone()


def insert(conn, promo):
    row = conn.execute('''INSERT INTO orders.promo_codes(code,description,kind,value,starts_at,ends_at,
            min_subtotal_cents,max_uses,once_per_customer) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (code) DO NOTHING RETURNING code_id''',
        (promo.code.upper(), promo.description, promo.kind, promo.value, promo.starts_at, promo.ends_at,
         promo.min_subtotal_cents, promo.max_uses, promo.once_per_customer)).fetchone()
    if row is None:
        return None
    for product_id in sorted(set(promo.targets.product_ids)):
        conn.execute('INSERT INTO orders.promo_code_targets(code_id,product_id) VALUES(%s,%s)', (row['code_id'], product_id))
    for category in sorted(set(promo.targets.categories)):
        conn.execute('INSERT INTO orders.promo_code_targets(code_id,category) VALUES(%s,%s)', (row['code_id'], category))
    return row['code_id']


def deactivate(conn, code):
    return conn.execute('UPDATE orders.promo_codes SET active=false WHERE code=%s RETURNING code_id', (code,)).fetchone()


def listing(conn):
    """Codes with their usage: active uses, released uses, discount granted and net revenue of paid orders."""
    return conn.execute('''SELECT c.code_id,c.code,c.description,c.kind,c.value,c.starts_at,c.ends_at,c.min_subtotal_cents,
            c.max_uses,c.used_count,c.once_per_customer,c.active,c.created_at,
            count(r.*) FILTER (WHERE r.status='RELEASED') AS released_count,
            coalesce(sum(r.discount_cents) FILTER (WHERE o.status IN ('PAID','SHIPPED','DELIVERED')),0) AS discount_granted_cents,
            coalesce(sum(o.total_cents) FILTER (WHERE o.status IN ('PAID','SHIPPED','DELIVERED')),0) AS revenue_cents,
            coalesce((SELECT json_agg(json_build_object('product_id',t.product_id,'category',t.category) ORDER BY t.target_id)
                      FROM orders.promo_code_targets t WHERE t.code_id=c.code_id),'[]'::json) AS targets
        FROM orders.promo_codes c LEFT JOIN orders.promo_redemptions r USING(code_id)
        LEFT JOIN orders.orders o ON o.order_id=r.order_id
        GROUP BY c.code_id ORDER BY c.created_at DESC,c.code_id DESC LIMIT 500''').fetchall()
