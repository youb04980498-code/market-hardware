"""Step 14: cost of one streaming micro-batch as the event history grows, before vs after, on a
throw-away MinIO bucket (never the platform's lakehouse), and proof that both produce the same tables.

Runs inside the analytics-worker image (Spark + Delta). The former ingest is the committed
market_lakehouse/main.py of the given revision, mounted at /bench/main_before.py:

    git show <rev>:data/pipelines/lakehouse/market_lakehouse/main.py > <dir>/main_before.py
    docker compose --profile analytics run --rm --no-deps -e ANALYTICS_S3_ACCESS_KEY= -e ANALYTICS_S3_SECRET_KEY=
        -v <dir>:/bench:ro -v ./scripts:/bench-scripts:ro --entrypoint python analytics-worker
        /bench-scripts/benchmark-stream-ingest.py --batches 30 > docs/evidence/etape14-streaming/stream-ingest.json

Each batch: 1 000 Kafka records -- new valid events, redeliveries of earlier events, conflicting
redeliveries (same event_id, other payload) and invalid JSON. Status writes and refreshes are stubbed.
"""
import argparse
import importlib.util
import json
import os
import random
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

os.environ['ANALYTICS_REFRESH_MODE'] = 'job'


def bucket_client():
    from market_analytics.config import s3
    return s3()


def make_batches(batches, size, seed=20261120):
    """Deterministic Kafka-like rows: (topic, partition, offset, key, value, timestamp)."""
    rng, sent, offset, out = random.Random(seed), [], 0, []
    start = datetime(2026, 11, 27, 6, tzinfo=UTC)
    for number in range(batches):
        rows = []
        for _ in range(size):
            roll = rng.random()
            if roll < 0.02 and sent:                      # redelivery, same content
                body = rng.choice(sent)
            elif roll < 0.03 and sent:                    # conflicting redelivery, same event_id
                previous = json.loads(rng.choice(sent))
                previous['payload'] = {'total_cents': rng.randint(1, 10**6)}
                body = json.dumps(previous)
            elif roll < 0.04:                             # not JSON
                body = '{"broken": '
            else:
                occurred = start + timedelta(seconds=len(sent))
                body = json.dumps({
                    'event_id': str(uuid.UUID(int=rng.getrandbits(128), version=4)), 'event_type': 'order.created',
                    'version': 1, 'aggregate_id': str(rng.randint(1, 10**7)), 'aggregate_type': 'order',
                    'occurred_at': occurred.isoformat().replace('+00:00', 'Z'), 'correlation_id': str(uuid.uuid4()),
                    'causation_id': None, 'idempotency_key': None, 'source': 'orders',
                    'payload': {'total_cents': rng.randint(1, 10**6)}})
                sent.append(body)
            rows.append(('market.orders.v1', 0, offset, None, body.encode(), start + timedelta(seconds=offset)))
            offset += 1
        out.append((number, rows))
    return out


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TABLES = ('raw/kafka_events', 'staging/invalid_events', 'curated/events')


def compact(spark, path):
    """Delta OPTIMIZE (bin-packing) of the stream-owned tables; returns its duration."""
    from delta.tables import DeltaTable
    began = time.monotonic()
    for table in TABLES:
        DeltaTable.forPath(spark, path(table)).optimize().executeCompaction()
    return round(time.monotonic() - began, 2)


def file_counts(spark, path):
    from delta.tables import DeltaTable
    return {table: DeltaTable.forPath(spark, path(table)).detail().collect()[0]['numFiles'] for table in TABLES}


def run(module, spark, batches, schema, path, optimize_every=0):
    module.status = lambda *a, **k: None
    module.refresh = lambda *a, **k: None
    durations, compactions = [], []
    for number, rows in batches:
        frame = spark.createDataFrame(rows, schema)
        began = time.monotonic()
        module.ingest(spark, frame, number)
        durations.append(round(time.monotonic() - began, 2))
        if optimize_every and (number + 1) % optimize_every == 0:
            compactions.append(compact(spark, path))
        print(f'  {module.__name__} batch {number}: {durations[-1]} s', file=sys.stderr, flush=True)
    return durations, compactions


def tables(spark, path):
    out = {}
    for table in TABLES:
        frame = spark.read.format('delta').load(path(table)).drop('ingested_at')
        out[table] = sorted(json.dumps(r.asDict(), sort_keys=True, default=str) for r in frame.collect())
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--batches', type=int, default=30)
    parser.add_argument('--size', type=int, default=1000)
    parser.add_argument('--variants', default='before,after')
    parser.add_argument('--optimize-every', type=int, default=10)
    args = parser.parse_args(argv)
    s3 = bucket_client()
    variants = args.variants.split(',')
    names = {label: 'market-bench-' + uuid.uuid4().hex[:10] for label in variants}
    for name in names.values():
        s3.create_bucket(Bucket=name)
    from market_lakehouse.spark import path, session
    spark = session('StreamIngestBenchmark', cores=2)
    schema = 'topic string,partition int,offset long,key binary,value binary,timestamp timestamp'
    batches = make_batches(args.batches, args.size)
    result = {'measured_at': datetime.now(UTC).isoformat(), 'batches': args.batches, 'batch_size': args.size}
    try:
        produced = {}
        after = '/app/data/pipelines/lakehouse/market_lakehouse/main.py'
        modules = {'before': ('main_before', '/bench/main_before.py'), 'after': ('main_after', after),
                   'after_optimize': ('main_after_optimize', after)}
        for label in variants:
            module = load(*modules[label])
            os.environ['ANALYTICS_BUCKET'] = names[label]
            seconds, compactions = run(module, spark, batches, schema, path,
                                       args.optimize_every if label == 'after_optimize' else 0)
            result[label] = {'seconds_per_batch': seconds, 'files': file_counts(spark, path)}
            if compactions:
                result[label]['compaction_seconds'] = compactions
            produced[label] = tables(spark, path)
            result[label]['rows'] = {table: len(rows) for table, rows in produced[label].items()}
        result['same_tables'] = all(produced[label] == produced[variants[0]] for label in variants)
        for label in variants:
            seconds = result[label]['seconds_per_batch']
            result[label].update(first_5_mean=round(sum(seconds[:5]) / 5, 2), last_5_mean=round(sum(seconds[-5:]) / 5, 2),
                                 total=round(sum(seconds), 1))
    finally:
        spark.stop()
        for name in names.values():
            for page in s3.get_paginator('list_objects_v2').paginate(Bucket=name):
                for item in page.get('Contents', []):
                    s3.delete_object(Bucket=name, Key=item['Key'])
            s3.delete_bucket(Bucket=name)
    print(json.dumps(result, indent=2))
    return 0 if result['same_tables'] else 1


if __name__ == '__main__':
    sys.exit(main())
