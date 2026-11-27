"""SQL on payments.notification_deliveries (step 21). Transactions are opened by services/."""

CONSUMER = 'notification-worker'
LEASE_SECONDS = 60


def lock_invoice(conn, invoice_id):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('notification'), %s::int)", (invoice_id % 2147483647,))


def by_invoice(conn, invoice_id):
    return conn.execute('SELECT * FROM payments.notification_deliveries WHERE invoice_id=%s', (invoice_id,)).fetchone()


def issued_invoice(conn, invoice_id):
    return conn.execute("SELECT * FROM payments.invoices WHERE invoice_id=%s AND status='ISSUED'", (invoice_id,)).fetchone()


def create(conn, invoice_id, recipient, message_id):
    return conn.execute('''INSERT INTO payments.notification_deliveries(invoice_id,recipient,status,message_id)
        VALUES(%s,%s,'PENDING',%s) ON CONFLICT DO NOTHING RETURNING *''', (invoice_id, recipient, message_id)).fetchone()


def claim_due(conn, limit):
    """PENDING deliveries whose next attempt is due, leased for LEASE_SECONDS, with their invoice."""
    return conn.execute('''WITH due AS (
            SELECT delivery_id FROM payments.notification_deliveries WHERE status='PENDING'
              AND (next_attempt_at IS NULL OR next_attempt_at<=now()) ORDER BY delivery_id LIMIT %s FOR UPDATE SKIP LOCKED)
        UPDATE payments.notification_deliveries d SET next_attempt_at=now()+make_interval(secs => %s)
        FROM due, payments.invoices i WHERE d.delivery_id=due.delivery_id AND i.invoice_id=d.invoice_id
        RETURNING d.*, i.invoice_number, i.order_id, i.payment_id, i.total_cents, i.issued_at, i.pdf_object_key''',
        (limit, LEASE_SECONDS)).fetchall()


def sent(conn, delivery_id):
    return conn.execute('''UPDATE payments.notification_deliveries SET status='SENT',attempts=attempts+1,sent_at=now(),
        last_error=NULL,next_attempt_at=NULL WHERE delivery_id=%s AND status='PENDING' RETURNING *''',
        (delivery_id,)).fetchone()


def failed_attempt(conn, delivery_id, error, delay_seconds, give_up):
    return conn.execute('''UPDATE payments.notification_deliveries SET attempts=attempts+1,last_error=%s,
        status=CASE WHEN %s THEN 'FAILED' ELSE status END,
        next_attempt_at=CASE WHEN %s THEN NULL ELSE now()+make_interval(secs => %s) END
        WHERE delivery_id=%s AND status='PENDING' RETURNING *''',
        (error[:200], give_up, give_up, delay_seconds, delivery_id)).fetchone()


def latest_sent_at(conn, invoice_id):
    row = conn.execute("SELECT sent_at FROM payments.notification_deliveries WHERE invoice_id=%s AND status='SENT'",
                       (invoice_id,)).fetchone()
    return row['sent_at'] if row else None
