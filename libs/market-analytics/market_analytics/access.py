"""Step 12a: one MinIO account per compute engine over the single lakehouse bucket.

Object storage is the shared foundation; each engine may read it, but may only write the Delta
tables (prefixes) it owns -- one writer per table, now enforced by storage, not only by convention:
- lakehouse-stream     : always-on Kafka ingestion (event tables and their checkpoints);
- lakehouse-clickstream: always-on clickstream ingestion (raw clicks and their checkpoints);
- lakehouse-batch      : on-demand batch job (snapshot, staging, curated, consumption, job metadata);
- lakehouse-sql        : on-demand interactive SQL (read only, no write anywhere).
"""
from market_analytics.model import SCHEMAS

STREAM_TABLES = ['raw/kafka_events', 'staging/invalid_events', 'curated/events',
                 'checkpoints/kafka_ingestion_v1', 'checkpoints/order_spikes_v1']
CLICKSTREAM_TABLES = ['raw/clickstream', 'checkpoints/clickstream_raw_v1', 'checkpoints/clickstream_sessions_v1']
BATCH_TABLES = ['raw/source', 'raw/source_snapshots', 'consumption', 'metadata/batch_runs',
                *(f'{zone}/{name}' for zone in ('staging', 'curated') for name in SCHEMAS)]
ENGINES = {
    'lakehouse-stream': STREAM_TABLES,
    'lakehouse-clickstream': CLICKSTREAM_TABLES,
    'lakehouse-batch': BATCH_TABLES,
    'lakehouse-sql': [],
}
READ = ['s3:GetObject']
LIST = ['s3:ListBucket', 's3:GetBucketLocation', 's3:ListBucketMultipartUploads']
WRITE = ['s3:PutObject', 's3:DeleteObject', 's3:AbortMultipartUpload', 's3:ListMultipartUploadParts']


def policy(bucket, owned):
    """IAM-style policy: list and read the whole bucket, write only the owned table prefixes."""
    statements = [
        {'Effect': 'Allow', 'Action': LIST, 'Resource': [f'arn:aws:s3:::{bucket}']},
        {'Effect': 'Allow', 'Action': READ, 'Resource': [f'arn:aws:s3:::{bucket}/*']},
    ]
    if owned:
        # `prefix/*` covers the table files and its directory marker `prefix/`, never a sibling table.
        statements.append({'Effect': 'Allow', 'Action': WRITE,
                           'Resource': [f'arn:aws:s3:::{bucket}/{prefix}/*' for prefix in owned]})
    return {'Version': '2012-10-17', 'Statement': statements}


def may_write(owned, key):
    """Same rule as the policy, for tests and diagnostics: may this engine write this object key?"""
    return any(key == prefix + '/' or key.startswith(prefix + '/') for prefix in owned)
