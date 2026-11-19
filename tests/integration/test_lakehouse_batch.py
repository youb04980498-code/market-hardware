"""Step 12b, live: the on-demand batch job runs, publishes, exits; a second writer is refused.

Needs the platform (postgres, minio, catalog) and the analytics-worker image.
"""
import json
import subprocess

from market_analytics.config import BATCH_LOCK, ROOT, connect, writer_lock

RUN = ['docker', 'compose', '--profile', 'batch', 'run', '--rm', 'lakehouse-batch']


def run_batch(timeout=900):
    result = subprocess.run(RUN, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',
                            timeout=timeout, check=False)
    lines = [line for line in result.stdout.splitlines() if line.startswith('{') and '"status"' in line]
    return result.returncode, json.loads(lines[-1]) if lines else {}


def test_a_second_batch_writer_is_refused_while_one_holds_the_tables():
    with writer_lock(BATCH_LOCK):  # this test plays the role of a running batch job
        code, summary = run_batch(timeout=300)
    assert code == 1
    assert summary == {'status': 'ERROR', 'error': 'ANALYTICS_BATCH_ALREADY_ACTIVE'}


def test_the_batch_job_publishes_the_current_release_then_exits():
    code, summary = run_batch()
    assert code == 0 and summary['status'] == 'COMPLETE', summary
    with connect() as conn:
        current = conn.execute('SELECT release_id FROM current_release').fetchone()['release_id']
    assert summary['release_id'] == current
    leftovers = subprocess.run(['docker', 'ps', '-a', '--filter', 'label=com.docker.compose.service=lakehouse-batch',
                                '--format', '{{.Names}}'], capture_output=True, text=True, check=False).stdout.split()
    assert leftovers == [], 'the compute engine must not stay up after its run'
