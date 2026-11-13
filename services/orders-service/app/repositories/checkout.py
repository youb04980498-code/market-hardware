"""SQL on orders.checkout_requests and orders.test_plans (checkout idempotency and test fault plans)."""
from ..models.order import CheckoutRequestRow


def prior(conn, user_id, key) -> CheckoutRequestRow | None:
    return conn.execute('SELECT * FROM orders.checkout_requests WHERE user_id=%s AND idempotency_key=%s', (user_id, key)).fetchone()


def key_lock(conn, user_id, key):
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (str(user_id) + ':' + key,))


def insert(conn, user_id, key, request_hash, order_id):
    conn.execute('INSERT INTO orders.checkout_requests(user_id,idempotency_key,request_hash,order_id) VALUES(%s,%s,%s,%s)', (user_id, key, request_hash, order_id))


def test_plan(conn, user_id, key):
    return conn.execute('SELECT * FROM orders.test_plans WHERE user_id=%s AND idempotency_key=%s', (user_id, key)).fetchone()


def insert_test_plan(conn, plan):
    conn.execute('''INSERT INTO orders.test_plans(user_id,idempotency_key,simulation,fault,reservation_ttl)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT(user_id,idempotency_key) DO NOTHING''',
            (plan.user_id, plan.idempotency_key, plan.simulation, plan.fault, plan.reservation_ttl))
