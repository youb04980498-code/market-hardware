"""Step 15: memory of one full batch refresh, phase by phase, on a throw-away MinIO bucket.

Runs inside the lakehouse-batch image (same limits as the real job). The source snapshot is read with the
read-only account as usual; every write outside the throw-away bucket (pipeline status, operational alerts,
release publication) is stubbed, so the platform's lakehouse and serving tables are never touched.

    docker compose --profile batch run --rm --no-deps -e ANALYTICS_S3_ACCESS_KEY= -e ANALYTICS_S3_SECRET_KEY=
        -v ./scripts:/bench-scripts:ro --entrypoint python lakehouse-batch
        /bench-scripts/benchmark-batch-memory.py --label before > docs/evidence/etape15-batch-memoire/before.json

Memory is read from the container's cgroup every 0.5 s: `memory.current` (what `docker stats` reports
includes reclaimable page cache) and `anon` from memory.stat (what the OOM killer cannot reclaim), plus the
resident memory of each process group (JVM, Python driver, PySpark workers). The produced release is
identified by its release id and a hash of the published document, to prove variants produce the same result.
"""
import argparse
import hashlib
import json
import os
import sys
import threading
import time
import uuid
from datetime import UTC, datetime

CGROUP = '/sys/fs/cgroup'
PHASE = ['start']


def read(name):
    try:
        with open(os.path.join(CGROUP, name)) as handle:
            return handle.read()
    except OSError:
        return None


def mib(value):
    return round(int(value) / 2**20, 1)


def anon_mib():
    stat = read('memory.stat') or ''
    for line in stat.splitlines():
        key, _, value = line.partition(' ')
        if key == 'anon':
            return mib(value)
    return None


def processes():
    """Resident memory per process group: java (Spark JVM), driver (this Python), workers (PySpark)."""
    groups = {'java': 0, 'driver': 0, 'workers': 0}
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as handle:
                command = handle.read().replace(b'\0', b' ').decode(errors='replace')
            with open(f'/proc/{pid}/status') as handle:
                rss = next(int(line.split()[1]) for line in handle if line.startswith('VmRSS:'))
        except (OSError, StopIteration):
            continue
        if 'java' in command.split(' ')[0]:
            groups['java'] += rss
        elif int(pid) == os.getpid():
            groups['driver'] += rss
        elif 'pyspark' in command or 'python' in command.split(' ')[0]:
            groups['workers'] += rss
    return {key: round(value / 1024, 1) for key, value in groups.items()}


class Sampler(threading.Thread):
    def __init__(self, began):
        super().__init__(daemon=True)
        self.began, self.done, self.samples = began, threading.Event(), []

    def run(self):
        while not self.done.is_set():
            current = read('memory.current')
            self.samples.append({'t': round(time.monotonic() - self.began, 1), 'phase': PHASE[0],
                                 'current_mib': mib(current) if current else None, 'anon_mib': anon_mib(),
                                 **processes()})
            self.done.wait(0.5)


def phased(module, name, label):
    """Wrap module.name so that samples taken while it runs carry its phase label."""
    original = getattr(module, name)

    def wrapper(*args, **kwargs):
        previous = PHASE[0]
        PHASE[0] = label(*args) if callable(label) else label
        try:
            return original(*args, **kwargs)
        finally:
            PHASE[0] = previous
    setattr(module, name, wrapper)


VOLATILE = ('snapshot_at', 'snapshot_boundary')          # when the snapshot was taken, not what it contains
VOLATILE_CHECKS = ('source_boundary', 'checked_at')
VOLATILE_COLUMNS = ('observed_at',)                       # inventory_snapshot: the capture time again


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def canonical(document):
    """Per-table hashes of the published document, rows sorted (Spark returns them in no guaranteed
    order), and one hash of everything else except the capture time and transaction boundary."""
    tables = {table: digest(sorted(json.dumps({k: v for k, v in row.items() if k not in VOLATILE_COLUMNS}, sort_keys=True)
                                   for row in rows))
              for table, rows in document['tables'].items()}
    rest = {k: v for k, v in document.items() if k not in VOLATILE + ('tables',)}
    rest['reconciliation'] = {k: v for k, v in rest.get('reconciliation', {}).items() if k not in VOLATILE_CHECKS}
    return {'document': digest({'tables': tables, **rest}), 'tables': tables}


def summarise(samples):
    phases = {}
    for sample in samples:
        row = phases.setdefault(sample['phase'], {'seconds': 0.0, 'peak_current_mib': 0, 'peak_anon_mib': 0,
                                                  'peak_java_mib': 0, 'peak_driver_mib': 0, 'peak_workers_mib': 0})
        row['seconds'] = round(row['seconds'] + 0.5, 1)
        for key in ('current', 'anon', 'java', 'driver', 'workers'):
            value = sample.get(key + '_mib', sample.get(key)) or 0
            row['peak_' + key + '_mib'] = max(row['peak_' + key + '_mib'], value)
    return phases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--label', default='before')
    args = parser.parse_args(argv)

    from market_analytics.config import env, s3
    from market_lakehouse import alerts, pipeline, source
    from market_lakehouse.spark import session

    name = 'market-bench-' + uuid.uuid4().hex[:10]
    client = s3()
    client.create_bucket(Bucket=name)
    os.environ['ANALYTICS_BUCKET'] = name
    published = {}
    pipeline.status = lambda *a, **k: None
    alerts.reconcile = lambda data: None
    pipeline.publish = lambda release_id, cutoff, document, fault=None: published.update(document=document)
    phased(source, 'capture', 'capture')
    pipeline.capture = source.capture
    phased(pipeline, 'append_release', lambda spark, frame, table, rid: 'write ' + table.split('/')[0])
    phased(pipeline, 'build_gold', 'gold')
    phased(pipeline, 'merge', lambda spark, frame, table, keys, *rest: 'write ' + table.split('/')[0])
    phased(pipeline, 'rows', 'collect gold')

    began = time.monotonic()
    sampler = Sampler(began)
    sampler.start()
    result = {'label': args.label, 'measured_at': datetime.now(UTC).isoformat(),
              'limit_mib': mib(read('memory.max')) if (read('memory.max') or 'max').strip().isdigit() else None,
              'submit_args': os.environ.get('PYSPARK_SUBMIT_ARGS'),
              'settings': {k: v for k, v in env().items() if k.startswith('BATCH_')}}
    try:
        spark = session('BatchMemoryBenchmark', cores=int(env().get('BATCH_CORES', '2')))
        PHASE[0] = 'refresh'
        try:
            outcome = pipeline.refresh(spark, force=True)
        finally:
            PHASE[0] = 'stop'
            spark.stop()
        result['status'] = 'COMPLETE'
        result['release_id'] = outcome['release_id']
        document = published['document']
        result['document_sha256'] = hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()
        # Spark returns the rows of a table in no guaranteed order: compare the rows as sets as well.
        result['canonical_sha256'] = canonical(document)
        result['table_rows'] = {table: len(rows) for table, rows in document['tables'].items()}
    except Exception as exc:  # noqa: BLE001 -- the measurement reports the failure
        result['status'] = 'ERROR'
        result['error'] = f'{type(exc).__name__}: {str(exc).splitlines()[0][:300] if str(exc) else ""}'
    finally:
        sampler.done.set()
        sampler.join()
        for page in client.get_paginator('list_objects_v2').paginate(Bucket=name):
            for item in page.get('Contents', []):
                client.delete_object(Bucket=name, Key=item['Key'])
        client.delete_bucket(Bucket=name)
    samples = sampler.samples
    peak = read('memory.peak')
    result.update(
        seconds=round(time.monotonic() - began, 1),
        cgroup_peak_mib=mib(peak) if peak and peak.strip().isdigit() else None,
        peak_current_mib=max((s['current_mib'] or 0 for s in samples), default=None),
        peak_anon_mib=max((s['anon_mib'] or 0 for s in samples), default=None),
        phases=summarise(samples), samples=samples[::4])
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'COMPLETE' else 1


if __name__ == '__main__':
    sys.exit(main())
