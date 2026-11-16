"""Logistics indicator and alert queries at volume (step 7): without, then with, the indexes of migration 020.

Runs on the isolated volume database market_volume (279 378 historical parcels). The "without" measure drops the
three indexes of migration 020 inside a transaction that is rolled back, so the database is never changed.
Each query is the exact SQL of stock-service (imported). Best of 3 runs after a warm-up.

Usage (repository root, after `python data/seeds/volume.py load --target bench`):
    python scripts/benchmark-logistics-indicators.py
"""
from __future__ import annotations

import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db  # tracked connection helpers

# The service's own SQL, imported rather than rewritten.
from stock_service.repositories import logistics

EVIDENCE = ROOT / 'docs/evidence/etape7-logistique'
PERIODS = {'one_day': ('2025-11-28', '2025-11-29'), 'black_friday_month': ('2025-11-01', '2025-12-01'),
           'whole_year': ('2025-11-01', '2026-11-01')}
INDEXES_020 = ['shipments_shipped_at_idx', 'shipments_delivered_at_idx', 'shipments_returned_at_idx']


def explain(conn, query, params):
    best, plan = None, None
    for _ in range(4):  # first run warms the cache
        lines = [r['QUERY PLAN'] for r in conn.execute('EXPLAIN (ANALYZE, BUFFERS) ' + query, params)]
        ms = float(lines[-1].split(':')[1].split()[0])
        best, plan = (ms, lines) if best is None or ms < best else (best, plan)
    return {'execution_ms': best, 'scans': [line.strip() for line in plan if 'Scan' in line], 'plan': plan}


def measure(conn):
    result = {}
    for name, (start, end) in PERIODS.items():
        result['indicators_' + name] = explain(conn, logistics.INDICATORS,
                                               {'start': start, 'end': end, 'include_test': False})
    result['alerts'] = explain(conn, logistics.ALERTS, {'hours': 24, 'limit': 100, 'include_test': False})
    result['alert_counts'] = explain(conn, logistics.ALERT_COUNTS, {'hours': 24, 'include_test': False})
    return result


def main() -> None:
    report = {'started_at': datetime.now(UTC).isoformat(), 'host': platform.platform(), 'database': 'market_volume'}
    with db.pg('market_volume') as conn:
        report['parcels'] = conn.execute('SELECT count(*) AS n FROM inventory.shipments').fetchone()['n']
        for index in INDEXES_020:
            conn.execute(f'DROP INDEX inventory.{index}')
        report['without_020'] = measure(conn)
        conn.rollback()  # the indexes are back
        report['with_020'] = measure(conn)
        conn.rollback()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'indicator-queries.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    for name in report['with_020']:
        print(f"{name:<32} without 020 {report['without_020'][name]['execution_ms']:>9.1f} ms   "
              f"with 020 {report['with_020'][name]['execution_ms']:>8.1f} ms")


if __name__ == '__main__':
    main()
