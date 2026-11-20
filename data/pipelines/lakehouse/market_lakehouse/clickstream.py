"""Clickstream worker (step 8, ADR 0017): Spark Structured Streaming on market.clickstream.v1.

Two streams over the same Kafka topic:
  raw        every event, appended to the lakehouse raw zone (Delta on MinIO: raw/clickstream, partitioned
             by day) — the replayable source for later analyses;
  sessions   event-time session windows per session_id (gap CLICKSTREAM_SESSION_GAP, default 30 minutes,
             watermark CLICKSTREAM_WATERMARK, default 10 minutes). A window is emitted once closed; each closed
             session is classified (market_lakehouse.sessions) and written to the analytics database:
             clickstream_sessions, abandoned_cart_items, and the alerts
               CART_ABANDONED           one abandoned cart worth at least CART_ALERT_MIN_CENTS (default 500 EUR)
               CART_ABANDONMENT_SPIKE   over the sessions closed in the last 5 minutes, at least
                                        CART_SPIKE_MIN_CARTS carts (default 20) and an abandonment rate of at
                                        least CART_SPIKE_RATE (default 0.85).

Runs in its own container (same image as the analytics worker), so that it does not wait for the analytics
worker's full database refresh, which does not finish with the volume dataset.
"""
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from market_analytics.config import connect, env
from market_lakehouse.alerts import upsert
from market_lakehouse.sessions import abandonment_rate, classify
from market_lakehouse.spark import compact, path, session

LOG = logging.getLogger('clickstream')
HEARTBEAT = Path('/tmp/clickstream-heartbeat')
FIELDS = '''event_id string, event_type string, version int, session_id string, user_id long, occurred_at string,
    received_at string, source string, product_id long, quantity int, unit_price_cents long, order_id long'''
TYPES = ('product_view', 'cart_add', 'cart_remove', 'checkout_start', 'checkout_complete')


def setting(name, default):
    return env().get(name, default)


def events(spark):
    from pyspark.sql import functions as F
    source = (spark.readStream.format('kafka')
              .option('kafka.bootstrap.servers', setting('KAFKA_BOOTSTRAP_SERVERS', 'kafka:19092'))
              .option('subscribe', setting('CLICKSTREAM_TOPIC', 'market.clickstream.v1'))
              .option('startingOffsets', 'earliest').option('failOnDataLoss', 'false')
              .option('maxOffsetsPerTrigger', 20000).load())
    parsed = source.select(F.from_json(F.col('value').cast('string'), FIELDS).alias('e'),
                           F.col('timestamp').alias('kafka_timestamp')).select('e.*', 'kafka_timestamp')
    # The contract is enforced at ingestion; this guard keeps malformed messages out of the windows.
    return (parsed.where(F.col('event_type').isin(*TYPES) & F.col('session_id').isNotNull()
                         & F.col('event_id').isNotNull() & F.col('occurred_at').isNotNull())
            .withColumn('event_time', F.to_timestamp('occurred_at')))


def store_sessions(batch, batch_id):
    rows = batch.collect()
    if not rows:
        return
    sessions = [classify(row['session_id'], [e.asDict() for e in row['events']]) for row in rows]
    minimum = int(setting('CART_ALERT_MIN_CENTS', '50000'))
    with connect() as conn:
        for s in sessions:
            inserted = conn.execute('''INSERT INTO clickstream_sessions(session_id,user_id,started_at,ended_at,product_views,
                cart_adds,reached_checkout,completed,order_id,cart_value_cents,abandoned,source)
                VALUES(%(session_id)s,%(user_id)s,%(started_at)s,%(ended_at)s,%(product_views)s,%(cart_adds)s,
                %(reached_checkout)s,%(completed)s,%(order_id)s,%(cart_value_cents)s,%(abandoned)s,%(source)s)
                ON CONFLICT (session_id) DO NOTHING RETURNING session_id''', s).fetchone()
            if inserted is None or not s['abandoned']:
                continue  # replayed batch: the session was already recorded
            for pid, line in s['items'].items():
                conn.execute('INSERT INTO abandoned_cart_items VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                             (s['session_id'], pid, line['quantity'], line['unit_price_cents']))
            if s['cart_value_cents'] >= minimum:
                upsert(conn, 'CART_ABANDONED', s['session_id'], {
                    'cart_value_cents': s['cart_value_cents'], 'lines': len(s['items']), 'user_id': s['user_id'],
                    'reached_checkout': s['reached_checkout'], 'ended_at': s['ended_at'].isoformat(),
                    'threshold_cents': minimum}, source='spark_session_window')
        spike(conn)
    LOG.info('Clickstream batch %s: %s sessions closed, %s abandoned', batch_id, len(sessions),
             sum(s['abandoned'] for s in sessions))


def spike(conn):
    """Abandonment surge over the sessions closed in the last 5 minutes (processing time)."""
    recent = conn.execute('''SELECT cart_adds, abandoned FROM clickstream_sessions
        WHERE closed_at >= now() - interval '5 minutes' ''').fetchall()
    rate, carts = abandonment_rate(recent)
    threshold, minimum = float(setting('CART_SPIKE_RATE', '0.85')), int(setting('CART_SPIKE_MIN_CARTS', '20'))
    if rate is not None and carts >= minimum and rate >= threshold:
        window = datetime.now(UTC).replace(second=0, microsecond=0)
        window -= timedelta(minutes=window.minute % 5)
        upsert(conn, 'CART_ABANDONMENT_SPIKE', window.isoformat(), {
            'window_start': window.isoformat(), 'carts': carts, 'abandonment_rate': round(rate, 4),
            'threshold': threshold, 'minimum_carts': minimum}, source='spark_session_window', severity='critical')


RAW_BATCHES = [0]  # micro-batches appended since the last compaction


def write_raw(batch, batch_id):
    from pyspark.sql import functions as F
    (batch.withColumn('day', F.to_date('event_time')).drop('kafka_timestamp')
     .write.format('delta').mode('append').partitionBy('day').save(path('raw/clickstream')))
    # Step 14: one append every 20 s left ~11 000 small files; compact the recent partitions
    # (today and yesterday, the only ones still receiving clicks) every CLICKSTREAM_COMPACT_BATCHES.
    RAW_BATCHES[0] += 1
    every = int(setting('CLICKSTREAM_COMPACT_BATCHES', '90'))
    if every and RAW_BATCHES[0] >= every:
        seconds = compact(batch.sparkSession, ['raw/clickstream'], where='day >= date_sub(current_date(), 1)')
        logging.getLogger('market-clickstream').info('raw/clickstream compacted in %s s', seconds)
        RAW_BATCHES[0] = 0


def main():
    logging.basicConfig(level=logging.INFO)
    from pyspark.sql import functions as F
    spark = session('MarketHardwareClickstream', cores=1)
    stream = events(spark)
    raw = (stream.writeStream.foreachBatch(write_raw)
           .option('checkpointLocation', path('checkpoints/clickstream_raw_v1'))
           .trigger(processingTime=setting('CLICKSTREAM_TRIGGER', '20 seconds')).start())
    windows = (stream.withWatermark('event_time', setting('CLICKSTREAM_WATERMARK', '10 minutes'))
               .dropDuplicatesWithinWatermark(['event_id'])
               .groupBy(F.session_window('event_time', setting('CLICKSTREAM_SESSION_GAP', '30 minutes')), 'session_id')
               .agg(F.collect_list(F.struct('event_type', 'occurred_at', 'event_time', 'user_id', 'source',
                                            'product_id', 'quantity', 'unit_price_cents', 'order_id')).alias('events')))
    # occurred_at as a timestamp for the session rules (ordering, stored times).
    windows = windows.withColumn('events', F.expr('transform(events, e -> named_struct('
        "'event_type', e.event_type, 'occurred_at', e.event_time, 'user_id', e.user_id, 'source', e.source, "
        "'product_id', e.product_id, 'quantity', e.quantity, 'unit_price_cents', e.unit_price_cents, "
        "'order_id', e.order_id))"))
    closed = (windows.writeStream.outputMode('append').foreachBatch(store_sessions)
              .option('checkpointLocation', path('checkpoints/clickstream_sessions_v1'))
              .trigger(processingTime=setting('CLICKSTREAM_TRIGGER', '20 seconds')).start())
    while raw.isActive and closed.isActive:
        HEARTBEAT.write_text(str(time.time()))
        raw.awaitTermination(10)
    for query in (raw, closed):
        if query.exception():
            raise query.exception()
    raise SystemExit(1)


if __name__ == '__main__':
    main()
