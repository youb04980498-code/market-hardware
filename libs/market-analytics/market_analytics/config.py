import os
from contextlib import contextmanager
from pathlib import Path

import boto3
import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[3]
TOPICS = tuple('market.' + s + '.v1' for s in ('auth', 'orders', 'inventory', 'payments'))


def env():
    return {**dotenv_values(ROOT / '.env'), **os.environ}


def connect(role='writer', autocommit=False):
    c = env()
    return psycopg.connect(host=c.get('PG_HOST', '127.0.0.1'),
        dbname='market_db' if role == 'reader' else 'market_analytics',
        user='market_analytics_' + role, password=c['PG_ANALYTICS_' + role.upper() + '_PASSWORD'],
        autocommit=autocommit, connect_timeout=5, row_factory=dict_row,
        application_name='market-analytics-' + role,
        options='-c statement_timeout=30000 -c lock_timeout=3000')


def s3_credentials():
    """Step 12a: each compute engine uses its own MinIO account (ANALYTICS_S3_ACCESS_KEY/SECRET_KEY,
    scripts/configure-lakehouse-access.py); the root account remains the fallback for older setups."""
    c = env()
    if c.get('ANALYTICS_S3_ACCESS_KEY') and c.get('ANALYTICS_S3_SECRET_KEY'):
        return c['ANALYTICS_S3_ACCESS_KEY'], c['ANALYTICS_S3_SECRET_KEY']
    return c['MINIO_ROOT_USER'], c['MINIO_ROOT_PASSWORD']


def s3():
    c = env()
    from botocore.config import Config
    access, secret = s3_credentials()
    return boto3.client('s3', endpoint_url=c.get('ANALYTICS_S3_ENDPOINT', 'http://127.0.0.1:9000'),
        aws_access_key_id=access, aws_secret_access_key=secret,
        region_name='us-east-1', config=Config(connect_timeout=3, read_timeout=10, retries={'max_attempts': 2}))


def bucket():
    return env().get('ANALYTICS_BUCKET', 'market-lakehouse')


# Step 12b: one writer per Delta table. The streaming worker owns the event tables (STREAM_LOCK);
# the on-demand batch job owns the snapshot, curated and consumption tables (BATCH_LOCK).
STREAM_LOCK = (606006, 'ANALYTICS_WRITER_ALREADY_ACTIVE')
BATCH_LOCK = (606007, 'ANALYTICS_BATCH_ALREADY_ACTIVE')


@contextmanager
def writer_lock(lock=STREAM_LOCK):
    # Session lock, not an open SQL transaction; all writer entry points use it.
    key, error = lock
    with connect(autocommit=True) as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(%s) AS locked', (key,)).fetchone()['locked']:
            raise RuntimeError(error)
        try:
            yield conn
        finally:
            conn.execute('SELECT pg_advisory_unlock(%s)', (key,))
