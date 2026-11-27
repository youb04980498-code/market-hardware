"""Step 22 measurement: the PC Build Solver on the real catalogue, through the gateway.

For every usage and budget of the grid: status, total, remaining budget, warehouse, score, whether every check is
validated, response time of a first and a second identical call, and whether both give the same build.
Read-only: nothing is reserved or ordered.

    python scripts/benchmark-pc-builder.py --out docs/evidence/etape22-pc-builder/run.json
"""
import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8080'
GRID = {'gaming': [30_000, 50_000, 80_000, 120_000, 200_000, 300_000],
        'creation': [60_000, 120_000, 250_000], 'office': [30_000, 50_000, 80_000]}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    config = dotenv_values(ROOT / '.env')
    token = httpx.post(BASE + '/api/auth/login', json={'username': config['DEV_CUSTOMER_EMAIL'],
                       'password': config['DEV_CUSTOMER_PASSWORD']}, timeout=30, trust_env=False).json()['access_token']
    headers = {'Authorization': 'Bearer ' + token}
    rows, first_times, second_times = [], [], []
    for usage, budgets in GRID.items():
        for budget in budgets:
            calls = []
            for _ in range(2):
                started = time.perf_counter()
                response = httpx.post(BASE + '/api/ai/builds', json={'budget_cents': budget, 'usage': usage},
                                      headers=headers, timeout=120, trust_env=False)
                calls.append((time.perf_counter() - started, response.json()))
            (t1, b1), (t2, b2) = calls
            first_times.append(t1)
            second_times.append(t2)
            checks = {c['rule']: c['status'] for c in b1['compatibility_checks']}
            rows.append({'usage': usage, 'budget_cents': budget, 'status': b1['status'],
                         'total_cents': b1['total_cents'], 'remaining_cents': b1['remaining_cents'],
                         'within_budget': b1['total_cents'] is None or b1['total_cents'] <= budget,
                         'warehouse_id': b1['warehouse_id'], 'performance_score': b1['performance_score'],
                         'parts': len(b1['items']), 'validated_checks': sum(s == 'VALIDATED' for s in checks.values()),
                         'unknown_checks': sorted(r for r, s in checks.items() if s == 'UNKNOWN'),
                         'minimum_budget_cents': (b1['alternatives'][0]['total_cents']
                                                  if b1['status'] == 'no_feasible_build' and b1['alternatives'] else None),
                         'same_build_twice': b1['build_id'] == b2['build_id'] and b1['items'] == b2['items'],
                         'first_call_s': round(t1, 3), 'second_call_s': round(t2, 3),
                         'feasible_plans': b1['solver']['feasible_plans'], 'edges_used': b1['solver']['edges_used']})
    result = {'measured_at': datetime.now(UTC).isoformat(timespec='seconds'), 'requests': len(rows),
              'builds': sum(r['status'] == 'BUILD' for r in rows),
              'no_feasible_build': sum(r['status'] == 'no_feasible_build' for r in rows),
              'never_over_budget': all(r['within_budget'] for r in rows),
              'reproducible': all(r['same_build_twice'] for r in rows),
              'first_call_s': {'median': round(statistics.median(first_times), 3), 'max': round(max(first_times), 3)},
              'second_call_s': {'median': round(statistics.median(second_times), 3), 'max': round(max(second_times), 3)},
              'grid': rows}
    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
