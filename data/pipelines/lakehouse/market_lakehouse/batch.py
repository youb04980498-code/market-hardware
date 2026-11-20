"""On-demand batch compute over the lakehouse (step 12b, storage/compute decoupling).

Starts, takes the batch writer lock, refreshes the snapshot release (raw -> staging -> curated ->
consumption -> published release), runs the queued backfill/quarterly jobs, then stops: between two
runs this engine holds no memory or CPU, while the data stays in object storage (MinIO + Delta).

    docker compose --profile batch run --rm lakehouse-batch [--force]

A second run while one is active is refused (ANALYTICS_BATCH_ALREADY_ACTIVE) -- one writer per table.
Prints one JSON summary line; exit code 0 on success, 1 on failure.

Step 15: the job refuses to start when the Spark driver heap leaves less than BATCH_NON_HEAP_MIB under the
container limit (BATCH_MEMORY_BUDGET_TOO_SMALL), instead of being killed at its peak in the middle of a refresh.
"""
import argparse
import json
import logging
import os
import re
import sys
import time
from datetime import UTC, datetime

from market_analytics.config import BATCH_LOCK, connect, env, writer_lock
from market_lakehouse.main import process_job
from market_lakehouse.pipeline import refresh, status
from market_lakehouse.spark import session

LOG = logging.getLogger('market-lakehouse-batch')
BUDGET_ERROR = 'BATCH_MEMORY_BUDGET_TOO_SMALL'
# Measured at volume (step 15): besides its heap, the batch needs about 0.9 GB of JVM off-heap memory,
# 0.9 GB for the Python driver holding the captured snapshot and 0.2 GB of PySpark workers; plus a margin.
NON_HEAP_MIB = 2304
UNITS = {'k': 1 / 1024, 'm': 1, 'g': 1024, 't': 1024 * 1024}


def driver_heap_mib(submit_args):
    """The --driver-memory of PYSPARK_SUBMIT_ARGS in MiB, or None when it is not set."""
    match = re.search(r'--driver-memory[ =](\d+)([kmgt])?b?(?![\w.])', submit_args or '', re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1)) * UNITS[(match.group(2) or 'm').lower()]


def container_limit_mib(path='/sys/fs/cgroup/memory.max'):
    """The cgroup v2 memory limit in MiB, or None without a limit (or outside a container)."""
    try:
        with open(path) as handle:
            value = handle.read().strip()
    except OSError:
        return None
    return int(value) / 2**20 if value.isdigit() else None


def check_memory_budget(heap, limit, non_heap=NON_HEAP_MIB):
    if heap is not None and limit is not None and limit - heap < non_heap:
        raise RuntimeError(BUDGET_ERROR)


def peak_rss_mb():
    """Peak resident memory of this Python process (the JVM is measured from the container)."""
    try:
        import resource  # Linux container; absent on Windows hosts
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def run(force=False):
    began = time.monotonic()
    summary = {'started_at': datetime.now(UTC).isoformat()}
    check_memory_budget(driver_heap_mib(os.environ.get('PYSPARK_SUBMIT_ARGS')), container_limit_mib(),
                        int(env().get('BATCH_NON_HEAP_MIB', NON_HEAP_MIB)))
    with writer_lock(BATCH_LOCK):
        spark = session('MarketHardwareBatch', cores=int(env().get('BATCH_CORES', '2')))
        try:
            with connect() as conn:
                conn.execute("UPDATE jobs SET status='QUEUED' WHERE status='RUNNING'")
            result = refresh(spark, force=force)
            summary.update(release_id=result['release_id'], unchanged=result['unchanged'])
            jobs = 0
            while process_job(spark):
                jobs += 1
            summary['jobs'] = jobs
        finally:
            spark.stop()
    summary.update(seconds=round(time.monotonic() - began, 1), python_peak_rss_mb=peak_rss_mb())
    return summary


def main(argv=None):
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--force', action='store_true', help='recompute even if the source snapshot is unchanged')
    args = parser.parse_args(argv)
    try:
        summary = run(args.force)
    except Exception as exc:  # noqa: BLE001 -- the job reports its failure and exits non-zero
        if str(exc) == BUDGET_ERROR:
            LOG.error('Batch refused: the driver heap leaves less than %s MiB under the container limit', NON_HEAP_MIB)
            print(json.dumps({'status': 'ERROR', 'error': BUDGET_ERROR}))
            return 1
        if str(exc) != BATCH_LOCK[1]:
            LOG.error('Batch failed: %s: %s', type(exc).__name__, str(exc).splitlines()[0][:400] if str(exc) else '')
            status('ERROR', type(exc).__name__)
        print(json.dumps({'status': 'ERROR', 'error': str(exc) if str(exc) == BATCH_LOCK[1] else type(exc).__name__}))
        return 1
    print(json.dumps({'status': 'COMPLETE', **summary}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
