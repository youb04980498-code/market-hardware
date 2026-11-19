"""On-demand batch compute over the lakehouse (step 12b, storage/compute decoupling).

Starts, takes the batch writer lock, refreshes the snapshot release (raw -> staging -> curated ->
consumption -> published release), runs the queued backfill/quarterly jobs, then stops: between two
runs this engine holds no memory or CPU, while the data stays in object storage (MinIO + Delta).

    docker compose --profile batch run --rm lakehouse-batch [--force]

A second run while one is active is refused (ANALYTICS_BATCH_ALREADY_ACTIVE) -- one writer per table.
Prints one JSON summary line; exit code 0 on success, 1 on failure.
"""
import argparse
import json
import logging
import sys
import time
from datetime import UTC, datetime

from market_analytics.config import BATCH_LOCK, connect, env, writer_lock
from market_lakehouse.main import process_job
from market_lakehouse.pipeline import refresh, status
from market_lakehouse.spark import session

LOG = logging.getLogger('market-lakehouse-batch')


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
        if str(exc) != BATCH_LOCK[1]:
            LOG.error('Batch failed: %s: %s', type(exc).__name__, str(exc).splitlines()[0][:400] if str(exc) else '')
            status('ERROR', type(exc).__name__)
        print(json.dumps({'status': 'ERROR', 'error': str(exc) if str(exc) == BATCH_LOCK[1] else type(exc).__name__}))
        return 1
    print(json.dumps({'status': 'COMPLETE', **summary}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
