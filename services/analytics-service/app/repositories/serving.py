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


def metrics_snapshot():
    with serving() as conn:
        row = conn.execute('SELECT * FROM pipeline_status WHERE singleton').fetchone()
        alerts = conn.execute("SELECT type,count(*) AS n FROM operational_alerts WHERE status<>'RESOLVED' GROUP BY type").fetchall()
        jobs = conn.execute('SELECT * FROM operational_batch_metrics').fetchall()
        release = conn.execute('SELECT r.document FROM releases r JOIN current_release c USING(release_id)').fetchone()
    return row, alerts, jobs, release
