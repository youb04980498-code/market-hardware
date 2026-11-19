"""Step 12a, live MinIO: each compute engine writes only the Delta tables it owns; SQL is read only.

Needs MinIO and scripts/configure-lakehouse-access.py. Probe objects are written under a dedicated
`_access_probe` name inside each prefix and removed by the owning account.
"""
import uuid

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import dotenv_values

from market_analytics.config import ROOT

ENV = dotenv_values(ROOT / '.env')
BUCKET = ENV.get('ANALYTICS_BUCKET') or 'market-lakehouse'


def client(engine):
    secret = ENV.get('LAKEHOUSE_' + engine.removeprefix('lakehouse-').upper() + '_SECRET_KEY')
    if not secret:
        pytest.skip('run scripts/configure-lakehouse-access.py first')
    return boto3.client('s3', endpoint_url='http://127.0.0.1:9000', aws_access_key_id=engine,
                        aws_secret_access_key=secret, region_name='us-east-1',
                        config=Config(retries={'max_attempts': 1}))


def denied(call):
    with pytest.raises(ClientError) as error:
        call()
    assert error.value.response['Error']['Code'] == 'AccessDenied'


def probe(prefix):
    return f'{prefix}/_access_probe/{uuid.uuid4().hex}'


@pytest.mark.parametrize('engine,owned', [
    ('lakehouse-batch', 'consumption/manifests'),
    ('lakehouse-stream', 'raw/kafka_events'),
    ('lakehouse-clickstream', 'raw/clickstream'),
])
def test_an_engine_writes_and_cleans_its_own_tables(engine, owned):
    s3, key = client(engine), probe(owned)
    s3.put_object(Bucket=BUCKET, Key=key, Body=b'probe')
    assert s3.get_object(Bucket=BUCKET, Key=key)['Body'].read() == b'probe'
    s3.delete_object(Bucket=BUCKET, Key=key)


@pytest.mark.parametrize('engine,foreign', [
    ('lakehouse-stream', 'consumption/manifests'),       # streaming never rewrites published Gold
    ('lakehouse-batch', 'raw/kafka_events'),             # the batch job never touches the event log
    ('lakehouse-clickstream', 'curated/orders'),
    ('lakehouse-stream', 'raw/kafka_events_shadow'),     # a sibling prefix is not the owned table
])
def test_an_engine_cannot_write_a_table_owned_by_another(engine, foreign):
    denied(lambda: client(engine).put_object(Bucket=BUCKET, Key=probe(foreign), Body=b'x'))


def test_the_sql_engine_reads_everything_and_writes_nothing():
    s3 = client('lakehouse-sql')
    listing = s3.list_objects_v2(Bucket=BUCKET, Prefix='consumption/', MaxKeys=5)
    assert listing['KeyCount'] >= 0
    for prefix in ('consumption/manifests', 'raw/kafka_events', 'curated/orders'):
        denied(lambda p=prefix: s3.put_object(Bucket=BUCKET, Key=probe(p), Body=b'x'))
    if listing.get('Contents'):
        key = listing['Contents'][0]['Key']
        s3.get_object(Bucket=BUCKET, Key=key)
        denied(lambda: s3.delete_object(Bucket=BUCKET, Key=key))
