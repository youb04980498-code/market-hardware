"""Reads from market_analytics: quarterly reports, pipeline status and metric inputs."""
from ..core.database import serving


def quarterly_latest():
    with serving() as conn:
        return conn.execute('SELECT DISTINCT ON(period) period,release_id,created_at,document FROM quarterly_reports ORDER BY period,created_at DESC').fetchall()


def quarter(period):
    with serving() as conn:
        return conn.execute('SELECT document FROM quarterly_reports WHERE period=%s ORDER BY created_at DESC LIMIT 1', (period,)).fetchone()


def pipeline_status():
    with serving() as conn:
        return conn.execute('SELECT * FROM pipeline_status WHERE singleton').fetchone()


# Reconciliation status of the current release, keyed by release id. The release document is tens of MB and
# /metrics runs on every Prometheus scrape: reading it each time saturated PostgreSQL. A release never changes
# once published, so its status is read once per release.
_RECONCILIATION = {}


def metrics_snapshot():
    with serving() as conn:
        row = conn.execute('SELECT * FROM pipeline_status WHERE singleton').fetchone()
        alerts = conn.execute("SELECT type,count(*) AS n FROM operational_alerts WHERE status<>'RESOLVED' GROUP BY type").fetchall()
        jobs = conn.execute('SELECT * FROM operational_batch_metrics').fetchall()
        current = conn.execute('SELECT release_id FROM current_release').fetchone()
        release = None
        if current:
            release_id = current['release_id']
            if release_id not in _RECONCILIATION:
                status = conn.execute("SELECT document->'reconciliation'->>'status' AS s FROM releases WHERE release_id=%s",
                                      (release_id,)).fetchone()
                _RECONCILIATION.clear()
                _RECONCILIATION[release_id] = status['s'] if status else None
            release = {'reconciliation_status': _RECONCILIATION[release_id]}
    return row, alerts, jobs, release
