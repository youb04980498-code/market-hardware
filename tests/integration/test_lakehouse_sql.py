"""Step 12d, live: two engines, one data. DuckDB reads the Delta tables the Spark batch wrote, and
agrees with the release served by the API; it refuses writes; it does not stay up after answering.

Needs MinIO, the lakehouse-sql image and a published release (lakehouse-batch).
"""
import json
import subprocess

from market_analytics.config import ROOT, connect

RUN = ['docker', 'compose', '--profile', 'sql', 'run', '--rm', 'lakehouse-sql']


def sql(*args):
    result = subprocess.run([*RUN, *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=300, check=False)
    lines = [line for line in result.stdout.splitlines() if line.startswith('{')]
    return result.returncode, json.loads(lines[-1]) if lines else {}


def test_duckdb_reads_the_same_figures_as_the_published_release():
    with connect() as conn:
        document = conn.execute('SELECT r.document FROM current_release c JOIN releases r USING (release_id)'
                                ).fetchone()['document']
    served = document['tables']['overview'][0]
    code, result = sql('--format', 'json', 'SELECT order_count, gross_cents, net_cents FROM overview')
    assert code == 0, result
    assert result['rows'] == [[served['order_count'], served['gross_cents'], served['net_cents']]]


def test_the_sql_engine_refuses_writes_before_touching_storage():
    code, result = sql("COPY (SELECT 1) TO 's3://market-lakehouse/consumption/_probe.parquet'")
    assert code == 2 and result['status'] == 'REFUSED'


def test_the_sql_engine_does_not_stay_up():
    code, _ = sql('--format', 'json', 'SELECT 1')
    assert code == 0
    leftovers = subprocess.run(['docker', 'ps', '-a', '--filter', 'label=com.docker.compose.service=lakehouse-sql',
                                '--format', '{{.Names}}'], capture_output=True, text=True, check=False).stdout.split()
    assert leftovers == []
