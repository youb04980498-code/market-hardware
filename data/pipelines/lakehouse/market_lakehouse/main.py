import base64
import contextlib
import hashlib
import json
import logging
import threading
import time
from datetime import UTC, datetime
from functools import wraps

from confluent_kafka import Consumer, TopicPartition
from delta.tables import DeltaTable
from psycopg.types.json import Jsonb
from pyspark.sql import Window
from pyspark.sql import functions as F

from market_analytics.config import BATCH_LOCK, TOPICS, connect, env, writer_lock
from market_lakehouse.events import parse_record
from market_lakehouse.pipeline import quarterly, refresh, status
from market_lakehouse.spark import compact, merge, path, session

BRONZE_SCHEMA = '''transport_id string,topic string,partition int,offset long,kafka_key string,
    kafka_timestamp string,raw_payload string,raw_base64 string,payload_hash string,ingested_at string,
    event_id string,event_type string,event_version int,occurred_at string,business_identity string,
    parsing_status string,error_code string,late boolean'''
SERIAL = threading.RLock()


def embedded_refresh():
    """Step 12b: 'job' leaves the snapshot refresh to the on-demand batch job (market_lakehouse.batch);
    'embedded' (default, former behaviour) refreshes inside this always-on worker."""
    return env().get('ANALYTICS_REFRESH_MODE', 'embedded') != 'job'
LOG = logging.getLogger('market-analytics')


def serialized(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with SERIAL:
            return function(*args, **kwargs)
    return wrapped


def to_records(rows, ingested_at=None):
    """Kafka rows (topic, partition, offset, key, value, timestamp) -> bronze records."""
    records = []
    for row in rows:
        body = bytes(row['value'] or b'')
        raw = body.decode('utf-8', errors='replace')
        record = parse_record(row['topic'], row['partition'], row['offset'],
            bytes(row['key']).decode('utf-8', errors='replace') if row['key'] else None,
            raw, row['timestamp'].replace(tzinfo=UTC), ingested_at)
        record['raw_base64'] = base64.b64encode(body).decode()
        try:
            record['payload_hash'] = hashlib.sha256(json.dumps(json.loads(raw), sort_keys=True).encode()).hexdigest()
        except ValueError:
            record['payload_hash'] = hashlib.sha256(body).hexdigest()
        if body.decode('utf-8', errors='replace').encode('utf-8') != body:
            record.update(parsing_status='INVALID', error_code='INVALID_UTF8')
        records.append(record)
    return records


def apply_rules(spark, records):
    """The streaming rules on one batch of records: the only writes to the stream-owned tables.

    Step 16: also what market_lakehouse.replay runs over the retained Kafka log (Kappa architecture:
    one processing code, a recomputation is a replay of the log)."""
    frame = spark.createDataFrame(records, BRONZE_SCHEMA)
    # Kafka offsets only grow: a record of this batch can only match a stored row whose offset is at
    # least the batch's smallest offset (transport_id equality implies offset equality), so Delta skips
    # every older file instead of reading the whole history.
    merge(spark, frame, 'raw/kafka_events', ['transport_id'],
          target_filter=f"t.offset >= {min(r['offset'] for r in records)}")
    # Step 14: only the identities delivered in this batch are re-examined. A conflict (one event_id,
    # two payloads) can only appear when a new delivery of that identity arrives, i.e. in this batch;
    # all deliveries of those identities are read back, so each rule decides on complete history.
    # Formerly every micro-batch re-ran the rules (and six counts) over the whole raw table.
    identities = sorted({r['business_identity'] for r in records if r['parsing_status'] == 'VALID'})
    raw = spark.read.format('delta').load(path('raw/kafka_events'))
    related = raw.where(F.col('business_identity').isin(identities)) if identities else raw.limit(0)
    conflicts = related.where("parsing_status='VALID'").groupBy('business_identity').agg(
        F.countDistinct('payload_hash').alias('payload_versions')).where('payload_versions>1').select('business_identity')
    bad = frame.where("parsing_status<>'VALID'").unionByName(
        related.join(conflicts, 'business_identity').withColumn('parsing_status', F.lit('INVALID')).withColumn('error_code', F.lit('CONFLICTING_EVENT_ID')))
    merge(spark, bad, 'staging/invalid_events', ['transport_id'])
    valid = related.where("parsing_status='VALID'").join(conflicts, 'business_identity', 'left_anti')
    window = Window.partitionBy('business_identity').orderBy('topic', 'partition', 'offset')
    unique = valid.withColumn('_rank', F.row_number().over(window)).where('_rank=1').drop('_rank')
    merge(spark, unique, 'curated/events', ['business_identity'])
    # Retain the original row and Delta history, but revoke its valid classification
    # when a later delivery reuses the identity for different content.
    (DeltaTable.forPath(spark, path('curated/events')).alias('target')
        .merge(conflicts.alias('conflict'), 'target.business_identity=conflict.business_identity')
        .whenMatchedUpdate(set={'parsing_status': "'INVALID'", 'error_code': "'CONFLICTING_EVENT_ID'"}).execute())


@serialized
def ingest(spark, batch, batch_id):
    records = to_records(batch.select('topic', 'partition', 'offset', 'key', 'value', 'timestamp').collect())
    if not records:
        return
    apply_rules(spark, records)
    metrics = {'last_ingestion_at': datetime.now(UTC).isoformat(), 'last_batch_id': batch_id,
               'batch_input_rows': len(records)}
    COMPACTION[0] += 1
    every = int(env().get('STREAM_COMPACT_BATCHES', '10'))
    if every and COMPACTION[0] >= every:  # step 14: small files are what made each batch slower
        metrics['last_compaction_seconds'] = compact(spark, STREAM_TABLES)
        COMPACTION[0] = 0
    if time.monotonic() - LAST_METRICS[0] >= metrics_interval():
        metrics.update(stream_metrics(spark))
        LAST_METRICS[0] = time.monotonic()
    status('RUNNING', metrics=metrics)
    if embedded_refresh():
        refresh(spark)


LAST_METRICS = [float('-inf')]
COMPACTION = [0]  # non-empty batches since the last compaction
STREAM_TABLES = ('raw/kafka_events', 'staging/invalid_events', 'curated/events')


def metrics_interval():
    """Whole-table counts every batch in 'embedded' mode (former behaviour), at most once a minute
    in the streaming-only 'job' mode (STREAM_METRICS_SECONDS)."""
    return 0 if embedded_refresh() else int(env().get('STREAM_METRICS_SECONDS', '60'))


def stream_metrics(spark):
    """Same definitions as before, read from the tables the rules maintain."""
    raw = spark.read.format('delta').load(path('raw/kafka_events'))
    invalid = spark.read.format('delta').load(path('staging/invalid_events'))
    curated = spark.read.format('delta').load(path('curated/events'))
    counts = {r['parsing_status']: r['count'] for r in raw.groupBy('parsing_status').count().collect()}
    distinct = curated.where("parsing_status='VALID'").count()
    # Every conflicting identity is recorded in invalid_events, even one that conflicted on arrival
    # and therefore never reached curated/events.
    conflicting = invalid.where("error_code='CONFLICTING_EVENT_ID'").select('business_identity').distinct()
    valid_count = raw.where("parsing_status='VALID'").join(conflicting, 'business_identity', 'left_anti').count()
    return {'bronze_records': sum(counts.values()),
            'invalid_records': invalid.count(),
            'unique_events': distinct, 'duplicate_records': valid_count - distinct,
            'late_records': raw.where('late').count()}

def measure_lag(query):
    progress = query.lastProgress
    if not progress or not progress.get('sources'):
        return
    end = progress['sources'][0].get('endOffset')
    if isinstance(end, str):
        end = json.loads(end)
    if not isinstance(end, dict):
        return
    probe = Consumer({'bootstrap.servers': env().get('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092'),
        'group.id': 'market-analytics-read-only-lag-probe', 'enable.auto.commit': False, 'log_level': 0})
    lag, partitions = 0, []
    try:
        for topic, positions in end.items():
            for partition, offset in positions.items():
                low, high = probe.get_watermark_offsets(TopicPartition(topic, int(partition)), timeout=3)
                lag += max(0, high - int(offset))
                partitions.append({'topic': topic, 'partition': int(partition), 'retained_start': low, 'end_offset': high, 'processed_end_offset': int(offset)})
    finally:
        probe.close()
    with connect() as conn:
        conn.execute('''UPDATE pipeline_status SET metrics=metrics||%s WHERE singleton''',
            (Jsonb({'kafka_lag': lag, 'lag_measured_at': datetime.now(UTC).isoformat(), 'partition_progress': partitions,
                'input_rows_per_second': progress.get('inputRowsPerSecond'),
                'processed_rows_per_second': progress.get('processedRowsPerSecond'),
                'last_batch_duration_ms': progress.get('durationMs', {}).get('triggerExecution')}),))


@serialized
def process_job(spark):
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE status='QUEUED' ORDER BY submitted_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
        if not job:
            return False
        conn.execute("UPDATE jobs SET status='RUNNING',started_at=now() WHERE job_id=%s", (job['job_id'],))
        if job['fault']:
            conn.execute('UPDATE jobs SET fault=NULL WHERE job_id=%s', (job['job_id'],))
    try:
        if job['fault'] and env().get('ANALYTICS_TESTING') != '1':
            raise RuntimeError('ANALYTICS_FAULT_CONTROLS_DISABLED')
        result = refresh(spark, fault=job['fault']) if job['kind'] == 'backfill' else quarterly(spark, job['year'], job['quarter'])
        state, error = 'COMPLETE', None
    except Exception as exc:  # noqa: BLE001 -- durable operational boundary
        result, state, error = None, 'ERROR', type(exc).__name__
    with connect() as conn:
        conn.execute('UPDATE jobs SET status=%s,error_code=%s,result=%s,completed_at=now() WHERE job_id=%s',
            (state, error, Jsonb(result), job['job_id']))
    metadata = spark.createDataFrame([(str(job['job_id']), job['kind'], state, error, datetime.now(UTC).isoformat())],
        'job_id string,kind string,status string,error_code string,completed_at string')
    merge(spark, metadata, 'metadata/batch_runs', ['job_id'])
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    embedded = embedded_refresh()
    with writer_lock(), (writer_lock(BATCH_LOCK) if embedded else contextlib.nullcontext()):
        status('STARTING')
        spark = session()
        try:
            if embedded:
                with connect() as conn:
                    conn.execute("UPDATE jobs SET status='QUEUED' WHERE status='RUNNING'")
                refresh(spark)
            query = (spark.readStream.format('kafka')
                .option('kafka.bootstrap.servers', env().get('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092'))
                .option('subscribe', ','.join(TOPICS)).option('startingOffsets', 'earliest')
                .option('failOnDataLoss', 'true').option('maxOffsetsPerTrigger', 1000).load()
                .writeStream.foreachBatch(lambda frame, bid: ingest(spark, frame, bid))
                .option('checkpointLocation', path('checkpoints/kafka_ingestion_v1'))
                .trigger(processingTime='15 seconds').start())
            from market_lakehouse.alerts import spikes, windowed_orders
            spike_source = (spark.readStream.format('kafka')
                .option('kafka.bootstrap.servers', env().get('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092'))
                .option('subscribe', 'market.orders.v1').option('startingOffsets', 'latest')
                .option('failOnDataLoss', 'true').load())
            spike_query = (windowed_orders(spike_source).writeStream.outputMode('update')
                .foreachBatch(spikes)
                .option('checkpointLocation', path('checkpoints/order_spikes_v1'))
                .trigger(processingTime='30 seconds').start())
            refreshed = time.monotonic()
            while query.isActive:
                if not spike_query.isActive:
                    raise RuntimeError('SPIKE_STREAM_TERMINATED')
                query.awaitTermination(2)
                if embedded and process_job(spark):
                    refreshed = time.monotonic()
                if time.monotonic() - refreshed >= int(env().get('ANALYTICS_REFRESH_SECONDS', '60')):
                    with SERIAL:
                        if embedded:
                            refresh(spark)
                        else:
                            status('RUNNING')  # streaming heartbeat for `market_analytics.cli health --stream`
                        measure_lag(query)
                    refreshed = time.monotonic()
            if query.exception():
                raise RuntimeError('STREAM_TERMINATED')
        except Exception as exc:
            status('ERROR', type(exc).__name__)
            LOG.error('Analytics worker stopped: %s', type(exc).__name__)
            raise
        finally:
            spark.stop()


if __name__ == '__main__':
    main()
