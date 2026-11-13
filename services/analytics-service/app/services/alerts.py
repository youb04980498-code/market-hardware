"""Operational alert lifecycle: ACTIVE -> ACKNOWLEDGED -> RESOLVED, with an actor audit row per change."""
from ..core.database import serving
from ..exceptions.errors import alert_not_found, fail
from ..repositories import alerts


def page(status, limit):
    with serving() as conn:
        return {'items': alerts.page(conn, status, limit)}


def detail(alert_id):
    with serving() as conn:
        row = alerts.by_id(conn, alert_id)
    if not row:
        alert_not_found()
    return row


def transition(alert_id, status, user):
    with serving() as conn:
        alerts.begin_write(conn)
        row = alerts.lock(conn, alert_id)
        if not row:
            alert_not_found()
        if row['status'] == 'RESOLVED' and status == 'ACKNOWLEDGED':
            fail(409, 'ALERT_RESOLVED', 'Resolved alerts cannot be acknowledged')
        if row['status'] != status:
            alerts.set_status(conn, alert_id, status)
            alerts.record_action(conn, alert_id, user['user_id'], status)
        return {'alert_id': alert_id, 'status': status}
