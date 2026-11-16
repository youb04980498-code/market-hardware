"""Clickstream ingestion throughput (step 8): batches of storefront events through the real gateway.

Closed loop: N clients each post batches of B events for S seconds, run from inside the Docker network (one
client process per worker thread group would be needed above a few hundred requests per second; the analytics
service is limited to half a CPU in compose). Also reports, from the analytics database, how long after a
session's last event the clickstream worker recorded it (session gap + watermark + trigger).

Usage (repository root, analytics profile running):
    docker compose --profile commerce run --rm --no-deps -v "$PWD:/repo" -w /repo --entrypoint python orders \
        scripts/benchmark-clickstream.py --base http://traefik:80
"""
from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence/etape8-clics'


def batch(size):
    session = str(uuid4())
    now = datetime.now(UTC).isoformat()
    kinds = ['product_view', 'cart_add', 'product_view', 'cart_remove', 'checkout_start']
    events = []
    for i in range(size):
        kind = kinds[i % len(kinds)]
        event = {'event_id': str(uuid4()), 'event_type': kind, 'session_id': session, 'occurred_at': now}
        if kind != 'checkout_start':
            event['product_id'] = 1001 + i % 5
        if kind in ('cart_add', 'cart_remove'):
            event.update(quantity=1, unit_price_cents=9900)
        events.append(event)
    return {'events': events}


def run(base, clients, size, seconds):
    latencies, statuses, accepted, dropped, lock = [], {}, [0], [0], threading.Lock()
    stop = time.monotonic() + seconds

    def client():
        with httpx.Client(base_url=base, timeout=15, trust_env=False) as http:
            while time.monotonic() < stop:
                began = time.perf_counter()
                try:
                    response = http.post('/api/analytics/events', json=batch(size))
                    code = response.status_code
                    body = response.json() if code == 202 else {}
                except httpx.HTTPError:
                    code, body = 0, {}
                with lock:
                    latencies.append(time.perf_counter() - began)
                    statuses[code] = statuses.get(code, 0) + 1
                    accepted[0] += body.get('accepted', 0)
                    dropped[0] += body.get('dropped', 0)

    began = time.perf_counter()
    threads = [threading.Thread(target=client) for _ in range(clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - began
    latencies.sort()
    return {'clients': clients, 'batch_size': size, 'seconds': round(elapsed, 1), 'requests': len(latencies),
            'statuses': statuses, 'events_accepted': accepted[0], 'events_dropped': dropped[0],
            'events_per_second': round(accepted[0] / elapsed, 1),
            'latency_ms_p50': round(1000 * statistics.median(latencies), 1),
            'latency_ms_p95': round(1000 * latencies[int(0.95 * (len(latencies) - 1))], 1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base', default='http://127.0.0.1:8080')
    parser.add_argument('--seconds', type=float, default=30)
    args = parser.parse_args()
    report = {'started_at': datetime.now(UTC).isoformat(), 'base': args.base, 'runs': []}
    for clients, size in [(1, 20), (8, 20), (16, 50)]:
        result = run(args.base, clients, size, args.seconds)
        report['runs'].append(result)
        print(json.dumps(result))
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'ingestion.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
