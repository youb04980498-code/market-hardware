"""SQL on orders.sagas and orders.saga_attempts. A lease (owner + expiry) gives one worker a Saga at a time."""
from ..models.order import SagaRow


def by_order(conn, order_id) -> SagaRow | None:
    return conn.execute('SELECT * FROM orders.sagas WHERE order_id=%s', (order_id,)).fetchone()


def lock(conn, order_id) -> SagaRow | None:
    return conn.execute('SELECT * FROM orders.sagas WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()


def insert(conn, order_id, correlation_id, simulation, fault, reservation_ttl, traceparent):
    conn.execute('''INSERT INTO orders.sagas(order_id,step,correlation_id,simulation,fault,reservation_ttl,traceparent)
                VALUES(%s,'RESERVE',%s,%s,%s,%s,%s)''', (order_id, correlation_id, simulation, fault, reservation_ttl, traceparent))


def request_cancel(conn, order_id):
    conn.execute('UPDATE orders.sagas SET cancel_requested=true,next_attempt_at=now() WHERE order_id=%s', (order_id,))


def mark_reservation_expired(conn, order_id):
    conn.execute("UPDATE orders.sagas SET step='RELEASE',cancel_requested=true,failure_code='RESERVATION_EXPIRED',next_attempt_at=now() WHERE order_id=%s", (order_id,))


def resume_after_fault(conn, order_id):
    conn.execute('UPDATE orders.sagas SET fault_consumed=true,next_attempt_at=now() WHERE order_id=%s', (order_id,))


def next_due(conn, order_id) -> SagaRow | None:
    return conn.execute('''SELECT * FROM orders.sagas WHERE step<>'DONE' AND next_attempt_at<=now()
            AND (lease_until IS NULL OR lease_until<now()) AND (%s::bigint IS NULL OR order_id=%s)
            ORDER BY next_attempt_at,order_id FOR UPDATE SKIP LOCKED LIMIT 1''', (order_id, order_id)).fetchone()


def lease(conn, owner, order_id) -> SagaRow:
    return conn.execute('''UPDATE orders.sagas SET lease_owner=%s,lease_until=now()+interval '20 seconds',
            updated_at=now() WHERE order_id=%s RETURNING *''', (owner, order_id)).fetchone()


def release_lease(conn, order_id, owner):
    conn.execute('UPDATE orders.sagas SET lease_owner=NULL,lease_until=NULL WHERE order_id=%s AND lease_owner=%s', (order_id, owner))


def lock_leased(conn, order_id, owner, step) -> SagaRow | None:
    return conn.execute('''SELECT * FROM orders.sagas WHERE order_id=%s AND lease_owner=%s AND step=%s FOR UPDATE''',
            (order_id, owner, step)).fetchone()


def move(conn, order_id, step, payment_id, failure):
    conn.execute('''UPDATE orders.sagas SET step=%s,payment_id=coalesce(%s,payment_id),failure_code=coalesce(%s,failure_code),
            attempts=0,next_attempt_at=now(),updated_at=now() WHERE order_id=%s''', (step, payment_id, failure, order_id))


def schedule_retry(conn, order_id, owner, step, code, next_attempt_at):
    conn.execute('''UPDATE orders.sagas SET attempts=attempts+1,failure_code=%s,next_attempt_at=%s,updated_at=now()
            WHERE order_id=%s AND lease_owner=%s AND step=%s''',
            (code, next_attempt_at, order_id, owner, step))


def consume_fault(conn, order_id, owner, step):
    return conn.execute('''UPDATE orders.sagas SET fault_consumed=true WHERE order_id=%s AND lease_owner=%s
            AND step=%s AND NOT fault_consumed RETURNING order_id''', (order_id, owner, step)).fetchone()


def postpone_one_hour(conn, order_id, step, owner):
    return conn.execute('''UPDATE orders.sagas SET next_attempt_at=now()+interval '1 hour'
            WHERE order_id=%s AND step=%s AND lease_owner=%s AND NOT cancel_requested AND NOT fault_consumed
            RETURNING order_id''', (order_id, step, owner)).fetchone()


def start_attempt(conn, attempt_id, order_id, step):
    conn.execute('INSERT INTO orders.saga_attempts(attempt_id,order_id,step) VALUES(%s,%s,%s)', (attempt_id, order_id, step))


def finish_attempt(conn, attempt_id, outcome):
    conn.execute("UPDATE orders.saga_attempts SET outcome=%s,completed_at=now() WHERE attempt_id=%s", (outcome, attempt_id))
