"""Step 12d measurements: cost of one on-demand SQL question over the lakehouse (DuckDB container).

Each run starts a fresh lakehouse-sql container, answers, and exits. Per query: container wall time,
engine setup (extensions, secret, views), query time, peak memory of the engine process.

Usage (repository root, platform running, a release published):
    python scripts/benchmark-sql.py [--runs 5]
Writes docs/evidence/etape12-stockage-calcul/sql-benchmark.json.
"""
import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'docs/evidence/etape12-stockage-calcul/sql-benchmark.json'
QUERIES = {
    'overview (gold, 1 row)': 'SELECT * FROM overview',
    'top products (gold, aggregate)': 'SELECT name, sum(net_cents) n FROM product_performance GROUP BY ALL '
                                      'ORDER BY n DESC LIMIT 10',
    'orders per day (curated, 205k rows of the current release)':
        'SELECT CAST(created_at AS DATE) d, count(*) FROM orders GROUP BY ALL ORDER BY d',
    'all releases (curated history, 700k+ rows)': 'SELECT release_id, count(*) FROM history_orders GROUP BY ALL',
}


def run(statement):
    began = time.monotonic()
    result = subprocess.run(['docker', 'compose', '--profile', 'sql', 'run', '--rm', 'lakehouse-sql', '--format',
                             'json', statement], cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=300, check=False)
    wall = time.monotonic() - began
    line = next(line for line in reversed(result.stdout.splitlines()) if line.startswith('{'))
    payload = json.loads(line)
    return {'wall_s': round(wall, 2), 'setup_s': payload['setup_s'], 'query_s': payload['query_s'],
            'row_count': payload['row_count'], 'peak_rss_mb': payload['peak_rss_mb']}


def summary(values):
    return {'median': round(statistics.median(values), 3), 'min': round(min(values), 3), 'max': round(max(values), 3)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--runs', type=int, default=5)
    args = parser.parse_args(argv)
    result = {'measured_at': datetime.now(UTC).isoformat(), 'host': platform.platform(), 'runs': args.runs,
              'queries': {}}
    for label, statement in QUERIES.items():
        runs = [run(statement) for _ in range(args.runs)]
        result['queries'][label] = {'statement': statement, 'row_count': runs[0]['row_count'],
                                    **{k: summary([r[k] for r in runs]) for k in
                                       ('wall_s', 'setup_s', 'query_s', 'peak_rss_mb')}}
    TARGET.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
