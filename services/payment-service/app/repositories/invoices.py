"""SQL on payments.invoices and the invoice worker's inbox (step 20). Transactions are opened by services/."""

CONSUMER = 'invoice-worker'
LEASE_SECONDS = 60


def remember(conn, event_id, event_type, consumer=CONSUMER):
    """True the first time this event is seen by the consumer (deduplication by event_id)."""
    return conn.execute('''INSERT INTO monitoring.consumer_inbox(consumer_name,event_id,event_type) VALUES(%s,%s,%s)
        ON CONFLICT(consumer_name,event_id) DO NOTHING RETURNING event_id''',
        (consumer, event_id, event_type)).fetchone() is not None


def lock_payment(conn, payment_id):
    """Serialises invoice creation per payment (the UNIQUE payment_id constraint stays the last guard)."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('invoice'), %s::int)", (payment_id % 2147483647,))


def by_payment(conn, payment_id):
    return conn.execute('SELECT * FROM payments.invoices WHERE payment_id=%s', (payment_id,)).fetchone()


def by_id(conn, invoice_id):
    return conn.execute('''SELECT i.*, p.owner_user_id,
        (SELECT d.sent_at FROM payments.notification_deliveries d WHERE d.invoice_id=i.invoice_id AND d.status='SENT') AS emailed_at
        FROM payments.invoices i
        JOIN payments.payments p USING(payment_id) WHERE i.invoice_id=%s''', (invoice_id,)).fetchone()


def latest_for_order(conn, order_id):
    return conn.execute('''SELECT i.*, p.owner_user_id,
        (SELECT d.sent_at FROM payments.notification_deliveries d WHERE d.invoice_id=i.invoice_id AND d.status='SENT') AS emailed_at
        FROM payments.invoices i
        JOIN payments.payments p USING(payment_id) WHERE i.order_id=%s
        ORDER BY (i.status='ISSUED') DESC, i.invoice_id DESC LIMIT 1''', (order_id,)).fetchone()


def create_pending(conn, payment):
    """PENDING invoice for the payment, dated now, numbered FA-<year>-<sequence>."""
    return conn.execute('''WITH n AS (SELECT nextval('payments.invoice_number_seq') AS seq, now() AS at)
        INSERT INTO payments.invoices(order_id,payment_id,invoice_number,issued_at,total_cents,pdf_object_key,status)
        SELECT %s, %s, 'FA-'||to_char(at AT TIME ZONE 'UTC','YYYY')||'-'||lpad(seq::text,6,'0'), at, %s,
               'invoices/'||to_char(at AT TIME ZONE 'UTC','YYYY')||'/FA-'||to_char(at AT TIME ZONE 'UTC','YYYY')||'-'||lpad(seq::text,6,'0')||'.pdf',
               'PENDING' FROM n RETURNING *''',
        (payment['order_id'], payment['payment_id'], payment['amount_cents'])).fetchone()


def claim_due(conn, limit):
    """PENDING invoices whose next rendering is due, leased for LEASE_SECONDS so one worker renders each.

    Each row also carries the payment.succeeded event that caused it (cause_event_id, correlation_id), so
    invoice.ready continues the checkout's correlation and names its cause."""
    return conn.execute('''UPDATE payments.invoices SET render_attempts=render_attempts+1,
            next_render_at=now()+make_interval(secs => %s)
        WHERE invoice_id IN (SELECT invoice_id FROM payments.invoices WHERE status='PENDING'
            AND (next_render_at IS NULL OR next_render_at<=now()) ORDER BY invoice_id LIMIT %s FOR UPDATE SKIP LOCKED)
        RETURNING payments.invoices.*,
            (SELECT e.event_id FROM payments.outbox_events e WHERE e.event_type='payment.succeeded'
              AND e.aggregate_id=payments.invoices.payment_id::text ORDER BY e.occurred_at LIMIT 1) AS cause_event_id,
            (SELECT e.correlation_id FROM payments.outbox_events e WHERE e.event_type='payment.succeeded'
              AND e.aggregate_id=payments.invoices.payment_id::text ORDER BY e.occurred_at LIMIT 1) AS correlation_id''',
        (LEASE_SECONDS, limit)).fetchall()


def issue(conn, invoice_id, cause_event_id=None):
    """PENDING -> ISSUED; the invoice_ready trigger writes invoice.ready to the outbox in this transaction."""
    if cause_event_id:
        conn.execute("SELECT set_config('market.causation_id',%s,true)", (str(cause_event_id),))
    return conn.execute('''UPDATE payments.invoices SET status='ISSUED',last_error=NULL,next_render_at=NULL
        WHERE invoice_id=%s AND status='PENDING' RETURNING *''', (invoice_id,)).fetchone()


def postpone(conn, invoice_id, error, delay_seconds):
    conn.execute('''UPDATE payments.invoices SET last_error=%s,next_render_at=now()+make_interval(secs => %s)
        WHERE invoice_id=%s AND status='PENDING' ''', (error[:200], delay_seconds, invoice_id))


def heartbeat(conn, state):
    conn.execute('''INSERT INTO monitoring.worker_status(worker_name,state) VALUES('invoice',%s)
        ON CONFLICT(worker_name) DO UPDATE SET checked_at=now(),state=excluded.state''', (state,))
