"""SQL on payments.payments, payments.payment_attempts and payments.financial_audit."""
from ..models.payment import PaymentRow


def order_lock(conn, order_id):
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (order_id,))


def by_order(conn, order_id) -> PaymentRow | None:
    return conn.execute('SELECT * FROM payments.payments WHERE order_id=%s AND owner_user_id IS NOT NULL', (order_id,)).fetchone()


def lock_by_order(conn, order_id) -> PaymentRow | None:
    return conn.execute('SELECT * FROM payments.payments WHERE order_id=%s AND owner_user_id IS NOT NULL FOR UPDATE', (order_id,)).fetchone()


def by_id(conn, payment_id) -> PaymentRow | None:
    return conn.execute('SELECT * FROM payments.payments WHERE payment_id=%s', (payment_id,)).fetchone()


def lock(conn, payment_id) -> PaymentRow | None:
    return conn.execute('SELECT * FROM payments.payments WHERE payment_id=%s FOR UPDATE', (payment_id,)).fetchone()


def insert_pending(conn, order_id, amount_cents, currency, owner_user_id, simulation, key) -> PaymentRow:
    return conn.execute('''INSERT INTO payments.payments(order_id,amount_cents,currency,owner_user_id,simulation,
                status,method,idempotency_key) VALUES(%s,%s,%s,%s,%s,'PENDING','SIMULATED_CARD',%s) RETURNING *''',
                (order_id, amount_cents, currency, owner_user_id, simulation, key)).fetchone()


def record_attempt(conn, payment_id, status, attempt) -> PaymentRow:
    return conn.execute('UPDATE payments.payments SET status=%s,attempts=%s WHERE payment_id=%s RETURNING *', (status, attempt, payment_id)).fetchone()


def insert_attempt(conn, payment_id, attempt, outcome):
    conn.execute('INSERT INTO payments.payment_attempts(payment_id,attempt,outcome) VALUES(%s,%s,%s)',
            (payment_id, attempt, outcome))


def audit_capture(conn, payment_id, amount_cents, reference):
    conn.execute('''INSERT INTO payments.financial_audit(payment_id,operation,amount_cents,reference)
                VALUES(%s,'CAPTURE',%s,%s) ON CONFLICT(operation,reference) DO NOTHING''',
                (payment_id, amount_cents, reference))


def audit_refund(conn, payment_id, amount_cents, reference):
    conn.execute('''INSERT INTO payments.financial_audit(payment_id,operation,amount_cents,reference)
                    VALUES(%s,'REFUND',%s,%s)''', (payment_id, amount_cents, reference))


def mark_refunded(conn, payment_id):
    conn.execute("UPDATE payments.payments SET status='REFUNDED' WHERE payment_id=%s", (payment_id,))
