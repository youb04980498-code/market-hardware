"""SQL on payments.refunds. notify_pending is the durable flag for Orders reconciliation."""
from ..models.payment import RefundRow


def lock_by_key(conn, payment_id, key) -> RefundRow | None:
    return conn.execute('SELECT * FROM payments.refunds WHERE payment_id=%s AND idempotency_key=%s FOR UPDATE', (payment_id, key)).fetchone()


def retry(conn, refund_id) -> RefundRow:
    return conn.execute("UPDATE payments.refunds SET status='PENDING',attempts=attempts+1 WHERE refund_id=%s RETURNING *", (refund_id,)).fetchone()


def insert_pending(conn, payment_id, key, amount_cents, request_hash) -> RefundRow:
    return conn.execute('''INSERT INTO payments.refunds(payment_id,idempotency_key,amount_cents,request_hash,status,attempts)
                    VALUES(%s,%s,%s,%s,'PENDING',1) RETURNING *''', (payment_id, key, amount_cents, request_hash)).fetchone()


def settle(conn, refund_id, failed) -> RefundRow:
    return conn.execute('UPDATE payments.refunds SET status=%s,notify_pending=%s WHERE refund_id=%s RETURNING *',
                ('FAILED' if failed else 'SUCCEEDED', not failed, refund_id)).fetchone()


def refunded_total(conn, payment_id) -> int:
    return conn.execute("SELECT coalesce(sum(amount_cents),0) AS amount FROM payments.refunds WHERE payment_id=%s AND status='SUCCEEDED'", (payment_id,)).fetchone()['amount']


def clear_notification(conn, payment_id):
    conn.execute("UPDATE payments.refunds SET notify_pending=false WHERE payment_id=%s AND status='SUCCEEDED'", (payment_id,))


def pending_notifications(conn):
    return conn.execute("SELECT DISTINCT payment_id FROM payments.refunds WHERE notify_pending AND status='SUCCEEDED' LIMIT 50").fetchall()
