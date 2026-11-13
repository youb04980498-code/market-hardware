"""SQL on operational_alerts and alert_actions. The API role may write only the granted alert columns."""
from ..models.alert import OperationalAlertRow


def page(conn, status, limit) -> list[OperationalAlertRow]:
    return conn.execute('''SELECT * FROM operational_alerts WHERE
                (%s::text IS NULL OR status=%s) ORDER BY last_observed_at DESC LIMIT %s''', (status, status, limit)).fetchall()


def by_id(conn, alert_id) -> OperationalAlertRow | None:
    return conn.execute('SELECT * FROM operational_alerts WHERE alert_id=%s', (alert_id,)).fetchone()


def begin_write(conn):
    # API role stays read-only by default. Only explicitly granted alert columns can be written.
    conn.execute('SET TRANSACTION READ WRITE')


def lock(conn, alert_id) -> OperationalAlertRow | None:
    return conn.execute('SELECT * FROM operational_alerts WHERE alert_id=%s FOR UPDATE', (alert_id,)).fetchone()


def set_status(conn, alert_id, status):
    conn.execute('''UPDATE operational_alerts SET status=%s,
                    resolved_at=CASE WHEN %s='RESOLVED' THEN now() ELSE NULL END,
                    acknowledged_at=CASE WHEN %s='ACKNOWLEDGED' THEN now() ELSE acknowledged_at END
                    WHERE alert_id=%s''', (status, status, status, alert_id))


def record_action(conn, alert_id, actor_id, action):
    conn.execute('INSERT INTO alert_actions(alert_id,actor_id,action) VALUES(%s,%s,%s)',
                 (alert_id, actor_id, action))
