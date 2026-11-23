"""Step 17: memory and latency of the analytics API under concurrent staff traffic (all report routes).

Usage (repository root, platform running): python scripts/benchmark-analytics-api.py --label after
Reads the container's cgroup memory peak before and after, and samples `docker stats` every second.
Writes docs/evidence/etape17-spof/analytics-api-<label>.json.
"""
import argparse
import asyncio
import json
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = 'market-hardware-analytics-1'
ROUTES = ['/api/analytics/overview', '/api/analytics/revenue?granularity=month', '/api/analytics/orders',
          '/api/analytics/products/top', '/api/analytics/customers', '/api/analytics/inventory',
          '/api/analytics/operations/today', '/api/analytics/health']


def cgroup(name):
    out = subprocess.run(['docker', 'exec', CONTAINER, 'cat', f'/sys/fs/cgroup/{name}'], capture_output=True,
                         text=True, check=False).stdout.strip()
    return round(int(out) / 2**20, 1) if out.isdigit() else out or None


def sampler(samples, done):
    while not done.is_set():
        current = cgroup('memory.current')
        if isinstance(current, float):
            samples.append(current)
        done.wait(1)


async def run(base, token, clients, seconds):
    results = []
    async with httpx.AsyncClient(base_url=base, timeout=30, trust_env=False,
                                 headers={'Authorization': 'Bearer ' + token}) as client:
        async def worker(index):
            began = time.monotonic()
            n = index
            while time.monotonic() - began < seconds:
                route = ROUTES[n % len(ROUTES)]
                n += 1
                start = time.monotonic()
                try:
                    status = (await client.get(route)).status_code
                except httpx.HTTPError as exc:
                    status = type(exc).__name__
                results.append((route.split('?')[0], status, time.monotonic() - start))
        await asyncio.gather(*(worker(i) for i in range(clients)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--label', required=True)
    parser.add_argument('--clients', type=int, default=20)
    parser.add_argument('--seconds', type=int, default=60)
    parser.add_argument('--base', default='http://127.0.0.1:8080')
    args = parser.parse_args()
    config = dotenv_values(ROOT / '.env')
    token = httpx.post(args.base + '/api/auth/login', json={'username': config['DEV_ADMIN_EMAIL'],
                       'password': config['DEV_ADMIN_PASSWORD']}, timeout=30, trust_env=False).json()['access_token']
    limit = subprocess.run(['docker', 'inspect', '-f', '{{.HostConfig.Memory}}', CONTAINER], capture_output=True,
                           text=True, check=False).stdout.strip()
    restarts_before = subprocess.run(['docker', 'inspect', '-f', '{{.RestartCount}}', CONTAINER], capture_output=True,
                                     text=True, check=False).stdout.strip()
    samples, done = [], threading.Event()
    thread = threading.Thread(target=sampler, args=(samples, done), daemon=True)
    thread.start()
    results = asyncio.run(run(args.base, token, args.clients, args.seconds))
    done.set()
    thread.join()
    by_route = {}
    for route in sorted({r[0] for r in results}):
        mine = [r for r in results if r[0] == route]
        latencies = sorted(r[2] for r in mine)
        by_route[route] = {'requests': len(mine), 'ok_percent': round(100 * sum(r[1] == 200 for r in mine) / len(mine), 1),
                           'p50_ms': round(1000 * statistics.median(latencies)),
                           'p95_ms': round(1000 * latencies[int(0.95 * (len(latencies) - 1))])}
    report = {'label': args.label, 'measured_at': datetime.now(UTC).isoformat(), 'clients': args.clients,
              'seconds': args.seconds, 'container_limit_mib': round(int(limit) / 2**20) if limit.isdigit() else None,
              'requests': len(results), 'ok_percent': round(100 * sum(r[1] == 200 for r in results) / len(results), 1),
              'statuses': dict(Counter(str(r[1]) for r in results)),
              'memory_current_max_mib': max(samples, default=None), 'memory_peak_mib': cgroup('memory.peak'),
              'restarts_before': restarts_before,
              'restarts_after': subprocess.run(['docker', 'inspect', '-f', '{{.RestartCount}}', CONTAINER],
                                               capture_output=True, text=True, check=False).stdout.strip(),
              'routes': by_route}
    out = ROOT / 'docs/evidence/etape17-spof' / f'analytics-api-{args.label}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'routes'}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
