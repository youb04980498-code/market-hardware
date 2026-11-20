"""Kafka replay (step 16, Kappa architecture): rebuild the stream-owned tables from the retained log.

In a Kappa architecture there is one processing code, the streaming one; a recomputation (new rule, bug
fix, lost table) is a replay of the log through that same code. This job reads the business topics from
their first offset up to the end offsets observed at its start, runs them through the streaming rules
(market_lakehouse.main.apply_rules) in chunks, into a TARGET bucket that is never the live lakehouse,
then compares the rebuilt tables with the live ones up to the same offsets. It never writes to Kafka
(no consumer group, no commit) nor to the live lakehouse, while the streaming worker keeps running.

    docker compose --profile batch run --rm --no-deps -e ANALYTICS_S3_ACCESS_KEY= -e ANALYTICS_S3_SECRET_KEY=
        --entrypoint python lakehouse-batch -m market_lakehouse.replay --target-bucket <throw-away bucket>

Refusals: KAFKA_LOG_TRUNCATED when retention has already deleted the beginning of a topic (a partial
replay would silently produce partial tables); REPLAY_TARGET_IS_LIVE when the target is the live bucket.
Prints one JSON report; exit code 0 when the rebuilt tables match, 1 otherwise.
"""
import argparse
import json
import logging
import os
import sys
import time
from datetime import UTC, datetime

from market_analytics.config import TOPICS, bucket, env

LOG = logging.getLogger('market-lakehouse-replay')
TRUNCATED = 'KAFKA_LOG_TRUNCATED'
TARGET_IS_LIVE = 'REPLAY_TARGET_IS_LIVE'
# Fields that depend on when a record was processed, not on the log: they cannot be replayed.
# `late` compares the event time with the processing time (parse_record), so a replay marks old events late.
PROCESSING_TIME_COLUMNS = ('ingested_at', 'late')
TABLES = {'raw/kafka_events': 'transport_id', 'staging/invalid_events': 'transport_id',
          'curated/events': 'business_identity'}


def watermarks(topics, bootstrap):
    """{topic: {partition: (first retained offset, end offset)}} read with a client that joins no group."""
    from confluent_kafka import Consumer, TopicPartition
    probe = Consumer({'bootstrap.servers': bootstrap, 'group.id': 'market-lakehouse-replay-probe',
                      'enable.auto.commit': False, 'log_level': 0})
    try:
        metadata = probe.list_topics(timeout=10)
        marks = {}
        for topic in topics:
            if topic not in metadata.topics:
                continue
            marks[topic] = {partition: probe.get_watermark_offsets(TopicPartition(topic, partition), timeout=10)
                            for partition in sorted(metadata.topics[topic].partitions)}
        return marks
    finally:
        probe.close()


def check_complete(marks):
    """A replay must start at the first offset ever written: refuse when retention removed any of it."""
    truncated = {f'{topic}:{partition}': low for topic, parts in marks.items()
                 for partition, (low, _high) in parts.items() if low > 0}
    if truncated:
        LOG.error('Kafka log truncated by retention, first retained offsets: %s', truncated)
        raise RuntimeError(TRUNCATED)


def check_target(target, live):
    if not target or target == live:
        raise RuntimeError(TARGET_IS_LIVE)


def chunks(marks, size):
    """(topic, partition, start, end) ranges of at most `size` offsets, from offset 0 to each end offset."""
    for topic, parts in sorted(marks.items()):
        for partition, (_low, high) in sorted(parts.items()):
            for start in range(0, high, size):
                yield topic, partition, start, min(start + size, high)


def read_range(spark, bootstrap, topic, partition, start, end):
    offsets = json.dumps({topic: {str(partition): start}}), json.dumps({topic: {str(partition): end}})
    return (spark.read.format('kafka').option('kafka.bootstrap.servers', bootstrap)
            .option('assign', json.dumps({topic: [partition]}))
            .option('startingOffsets', offsets[0]).option('endingOffsets', offsets[1]).load()
            .select('topic', 'partition', 'offset', 'key', 'value', 'timestamp').collect())


def until(frame, marks):
    """Rows of a live table whose transport offset lies before the replayed end offsets."""
    from pyspark.sql import functions as F
    condition = F.lit(False)
    for topic, parts in marks.items():
        for partition, (_low, high) in parts.items():
            condition = condition | ((F.col('topic') == topic) & (F.col('partition') == partition)
                                     & (F.col('offset') < high))
    return frame.where(condition)


def compare(spark, live_bucket, target_bucket, marks):
    """Per table: rows on each side and rows that differ, processing-time columns excluded."""
    report = {}
    for table, key in TABLES.items():
        live = until(spark.read.format('delta').load(f's3a://{live_bucket}/{table}'), marks)
        rebuilt = spark.read.format('delta').load(f's3a://{target_bucket}/{table}')
        columns = [c for c in rebuilt.columns if c not in PROCESSING_TIME_COLUMNS]
        live, rebuilt = live.select(*columns), rebuilt.select(*columns)
        report[table] = {'key': key, 'live_rows': live.count(), 'replayed_rows': rebuilt.count(),
                         'only_live': live.exceptAll(rebuilt).count(), 'only_replayed': rebuilt.exceptAll(live).count()}
        report[table]['identical'] = report[table]['only_live'] == 0 == report[table]['only_replayed']
    return report


def run(target_bucket, chunk_size=5000, topics=TOPICS):
    from market_lakehouse import main as streaming
    from market_lakehouse.spark import compact, session
    live_bucket = bucket()
    check_target(target_bucket, live_bucket)
    bootstrap = env().get('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092')
    marks = watermarks(topics, bootstrap)
    check_complete(marks)
    report = {'started_at': datetime.now(UTC).isoformat(), 'target_bucket': target_bucket, 'chunk_size': chunk_size,
              'watermarks': {f'{t}:{p}': {'first': low, 'end': high} for t, parts in marks.items()
                             for p, (low, high) in parts.items()}}
    spark = session('MarketHardwareReplay', cores=int(env().get('BATCH_CORES', '2')))
    try:
        os.environ['ANALYTICS_BUCKET'] = target_bucket  # apply_rules writes through path(): the target only
        began, records, batches = time.monotonic(), 0, 0
        for topic, partition, start, end in chunks(marks, chunk_size):
            rows = read_range(spark, bootstrap, topic, partition, start, end)
            if rows:
                streaming.apply_rules(spark, streaming.to_records(rows))
                records, batches = records + len(rows), batches + 1
                LOG.info('Replayed %s:%s [%s, %s): %s records', topic, partition, start, end, len(rows))
        if batches:
            compact(spark, streaming.STREAM_TABLES)
        seconds = time.monotonic() - began
        report.update(records=records, batches=batches, replay_seconds=round(seconds, 1),
                      records_per_second=round(records / seconds, 1) if seconds else None)
        report['tables'] = compare(spark, live_bucket, target_bucket, marks) if batches else {}
        report['identical'] = bool(batches) and all(t['identical'] for t in report['tables'].values())
    finally:
        os.environ['ANALYTICS_BUCKET'] = live_bucket
        spark.stop()
    return report


def drop(client, name):
    from botocore.exceptions import ClientError
    try:
        for page in client.get_paginator('list_objects_v2').paginate(Bucket=name):
            for item in page.get('Contents', []):
                client.delete_object(Bucket=name, Key=item['Key'])
        client.delete_bucket(Bucket=name)
    except ClientError:
        LOG.warning('Throw-away bucket %s could not be deleted', name)


def main(argv=None):
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--target-bucket', required=True, help='bucket receiving the rebuilt tables (never the live one)')
    parser.add_argument('--chunk-size', type=int, default=5000, help='Kafka offsets per replayed batch')
    parser.add_argument('--topics', default=','.join(TOPICS), help='comma-separated topics (default: business topics)')
    parser.add_argument('--throw-away', action='store_true',
                        help='create the target bucket first and delete it with its content after the report')
    args = parser.parse_args(argv)
    from market_analytics.config import s3
    client = s3() if args.throw_away else None
    try:
        check_target(args.target_bucket, bucket())
        if client:
            client.create_bucket(Bucket=args.target_bucket)
        report = run(args.target_bucket, args.chunk_size, tuple(args.topics.split(',')))
    except RuntimeError as exc:
        if str(exc) in (TRUNCATED, TARGET_IS_LIVE):
            print(json.dumps({'status': 'REFUSED', 'error': str(exc)}))
            return 1
        raise
    finally:
        if client and args.target_bucket != bucket():
            drop(client, args.target_bucket)
    print(json.dumps({'status': 'COMPLETE' if report['identical'] else 'DIFFERENT', **report}, indent=2))
    return 0 if report['identical'] else 1


if __name__ == '__main__':
    sys.exit(main())
