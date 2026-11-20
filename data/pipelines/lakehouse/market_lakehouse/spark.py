import time
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession

from market_analytics.config import bucket, env, s3_credentials


def session(name='MarketHardwareAnalytics', cores=2):
    c = env()
    access, secret = s3_credentials()
    builder = SparkSession.builder.appName(name).master(f'local[{cores}]')
    settings = {
        'spark.jars': ','.join(str(p) for p in Path('/app/jars').glob('*.jar')),
        'spark.sql.extensions': 'io.delta.sql.DeltaSparkSessionExtension',
        'spark.sql.catalog.spark_catalog': 'org.apache.spark.sql.delta.catalog.DeltaCatalog',
        'spark.sql.shuffle.partitions': str(cores), 'spark.default.parallelism': str(cores),
        'spark.sql.session.timeZone': 'UTC', 'spark.ui.enabled': 'false',
        'spark.driver.memory': '1g', 'spark.sql.adaptive.enabled': 'false',
        'spark.databricks.delta.snapshotPartitions': '2',
        'spark.hadoop.fs.s3a.endpoint': c.get('ANALYTICS_S3_ENDPOINT', 'http://minio:9000'),
        'spark.hadoop.fs.s3a.access.key': access,
        'spark.hadoop.fs.s3a.secret.key': secret,
        # Never delete parent directory markers: each engine may only write under the table prefixes it owns.
        'spark.hadoop.fs.s3a.directory.marker.retention': 'keep',
        'spark.hadoop.fs.s3a.aws.credentials.provider': 'org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider',
        'spark.hadoop.fs.s3a.path.style.access': 'true',
        'spark.hadoop.fs.s3a.connection.ssl.enabled': 'false',
        'spark.hadoop.fs.s3a.connection.maximum': '20',
        'spark.hadoop.fs.s3a.attempts.maximum': '3',
        'spark.hadoop.fs.s3a.retry.limit': '2',
        'spark.hadoop.fs.s3a.connection.establish.timeout': '3000',
        'spark.hadoop.fs.s3a.connection.timeout': '10000',
        'spark.hadoop.fs.s3a.change.detection.mode': 'none',
        'spark.hadoop.fs.s3a.multiobjectdelete.enable': 'false',
        'spark.delta.logStore.s3a.impl': 'io.delta.storage.S3SingleDriverLogStore',
        'spark.redaction.regex': '(?i)secret|password|token|access.key',
    }
    for key, value in settings.items():
        builder = builder.config(key, value)
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel('WARN')
    return spark


def path(name):
    return f's3a://{bucket()}/{name}'


def merge(spark, frame, name, keys, target_filter=None):
    """Insert-only Delta MERGE on keys. `target_filter` (a predicate on the target `t`, implied by key
    equality) lets Delta skip the files that cannot match, from their min/max statistics."""
    target = path(name)
    source = frame.dropDuplicates(keys)
    if DeltaTable.isDeltaTable(spark, target):
        condition = ' AND '.join([*(f't.`{k}`=s.`{k}`' for k in keys), *([target_filter] if target_filter else [])])
        DeltaTable.forPath(spark, target).alias('t').merge(source.alias('s'), condition).whenNotMatchedInsertAll().execute()
    else:
        source.write.format('delta').mode('errorifexists').save(target)


def append_release(spark, frame, name, release_id):
    """Write one immutable release of a snapshot table: append it, unless the release is already there.

    Cheaper than merge() on a table that keeps every release: no join with the whole history, and each
    append writes files holding a single release_id, so the presence check is answered from Delta
    file statistics. A retried refresh after a crash skips the tables it had already written."""
    from pyspark.sql import functions as F
    target = path(name)
    if DeltaTable.isDeltaTable(spark, target):
        existing = spark.read.format('delta').load(target).where(F.col('release_id') == release_id)
        if existing.limit(1).count():
            return False
        # Delta schema evolution: a column added upstream (e.g. shipping fees) extends the table
        # without rewriting older releases, which read it as null.
        frame.write.format('delta').mode('append').option('mergeSchema', 'true').save(target)
    else:
        frame.write.format('delta').mode('errorifexists').save(target)
    return True


def compact(spark, names, where=None):
    """Delta OPTIMIZE (bin-packing) of tables this engine owns; returns the seconds it took.

    Streaming appends a few small files per micro-batch; readers (the next batch, DuckDB, Spark) pay
    to list and open each of them. Compaction rewrites them into larger files without changing a row
    (dataChange=false); the former files stay for Delta time travel until a VACUUM."""
    from delta.tables import DeltaTable
    began = time.monotonic()
    for name in names:
        builder = DeltaTable.forPath(spark, path(name)).optimize()
        (builder.where(where) if where else builder).executeCompaction()
    return round(time.monotonic() - began, 2)
