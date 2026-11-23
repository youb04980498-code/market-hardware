"""Step 17: single points of failure, measured. One component at a time is stopped for 60 s while a probe
keeps using the platform through the real gateway, then started again.

For each component: success rate of every user journey before, during and after the outage, time until
the platform is steady again, and whether anything was lost: the final status of every order accepted
around the outage, and the business events still unpublished in the transactional outboxes.

The probe reuses the step 6 load test journeys (real accounts from .env, checkouts in an isolated TEST
warehouse created for the run, never a real one). Components are only stopped and started with
`docker compose stop|start` -- never removed, never with their volumes. PostgreSQL is not drilled unless
named explicitly (--components postgres): it is the application database.

Usage (repository root, platform running):
    python scripts/spof-drill.py [--components kafka,minio] [--outage 60]
Writes docs/evidence/etape17-spof/drill.json (or --output).
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'docs/evidence/etape17-spof'
DEFAULT = ('traefik', 'catalog-graphql', 'mongo', 'neo4j', 'redis', 'inventory', 'payments', 'outbox-publisher',
           'kafka', 'minio', 'unopim', 'analytics', 'analytics-worker')
JOURNEYS = ('shop', 'catalogue_list', 'product_page', 'compatible_parts', 'stock', 'cart_validate', 'analytics',
            'checkout')
CHECKOUT_EVERY = 5      # seconds between two probe checkouts (the other journeys: every second)
STEADY = 15             # consecutive seconds of every baseline-healthy journey succeeding = recovered
UNPUBLISHED = ("SELECT (SELECT count(*) FROM auth.outbox_events WHERE published_at IS NULL)"
               "+(SELECT count(*) FROM orders.outbox_events WHERE published_at IS NULL)"
               "+(SELECT count(*) FROM inventory.outbox_events WHERE published_at IS NULL)"
               "+(SELECT count(*) FROM payments.outbox_events WHERE published_at IS NULL)")


def load_test():
    spec = importlib.util.spec_from_file_location('load_test', ROOT / 'scripts/load-test.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compose(*args, check=True):
    result = subprocess.run(['docker', 'compose', *args], cwd=ROOT, capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise SystemExit(f'docker compose {" ".join(args)} failed: {result.stderr.strip()[:300]}')
    return result.stdout


def unpublished_events():
    out = compose('exec', '-T', 'postgres', 'sh', '-c',
                  f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "{UNPUBLISHED}"', check=False)
    return int(out.strip()) if out.strip().isdigit() else None


def health(service):
    container = compose('ps', '-q', service, check=False).strip()
    if not container:
        return 'absent'
    template = '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}'
    out = subprocess.run(['docker', 'inspect', '-f', template, container], capture_output=True, text=True, check=False)
    return out.stdout.strip()


class Probe:
    """One request per journey and per second (a checkout every CHECKOUT_EVERY s), results timestamped."""

    def __init__(self, lt, tokens, admin, wid, products):
        self.lt, self.tokens, self.admin, self.wid, self.products = lt, tokens, admin, wid, products
        self.results, self.orders, self.tick = [], [], 0

    def spec(self, journey, rng):
        if journey == 'shop':
            return 'GET', '/', None, None, None
        if journey == 'analytics':
            return 'GET', '/api/analytics/overview', None, self.admin, None
        return self.lt.request_for(journey, rng, self.tokens, self.wid, self.products)

    async def one(self, client, journey, method, path, body, token, key, phase):
        headers = {'Authorization': 'Bearer ' + token} if token else {}
        if key:
            headers['Idempotency-Key'] = key
        began = time.monotonic()
        try:
            response = await client.request(method, path, json=body, headers=headers)
            status = response.status_code
            ok = status < 400
            if ok and path == '/graphql':
                ok = not response.json().get('errors')
            if ok and journey == 'checkout':
                self.orders.append((phase, response.json().get('order_id'), key))
        except (httpx.HTTPError, ValueError) as exc:
            status, ok = type(exc).__name__, False
        self.results.append({'t': round(began, 2), 'phase': phase, 'journey': journey, 'ok': ok, 'status': status,
                             'ms': round((time.monotonic() - began) * 1000)})

    async def run(self, seconds, phase, rng, until=None):
        """Probe for `seconds`, or until `until()` is true (checked every second) within that bound."""
        async with httpx.AsyncClient(base_url=self.lt.BASE, timeout=5, trust_env=False) as client:
            tasks, began = [], time.monotonic()
            while time.monotonic() - began < seconds:
                for journey in JOURNEYS:
                    if journey == 'checkout' and self.tick % CHECKOUT_EVERY:
                        continue
                    tasks.append(asyncio.create_task(self.one(client, journey, *self.spec(journey, rng), phase)))
                self.tick += 1
                await asyncio.sleep(1)
                if until and until():
                    break
            await asyncio.gather(*tasks)


def rates(rows):
    out = {}
    for journey in JOURNEYS:
        mine = [r for r in rows if r['journey'] == journey]
        if mine:
            out[journey] = round(100 * sum(r['ok'] for r in mine) / len(mine), 1)
    return out


def steady(results, healthy, since):
    """True once every journey healthy at baseline succeeded in each of the last STEADY seconds."""
    now = time.monotonic()
    if now - since < STEADY:
        return False
    recent = [r for r in results if r['t'] >= now - STEADY and r['journey'] in healthy and r['journey'] != 'checkout']
    return bool(recent) and all(r['ok'] for r in recent)


async def drill(component, probe, rng, outage, recovery_limit):
    print(f'== {component}', file=sys.stderr, flush=True)
    before_events = unpublished_events()
    await probe.run(20, 'before', rng)
    baseline = rates([r for r in probe.results if r['phase'] == 'before'])
    healthy = {j for j, rate in baseline.items() if rate == 100.0}
    stopped_at = time.monotonic()
    compose('stop', component)
    await probe.run(outage, 'outage', rng)
    compose('start', component)
    started_at = time.monotonic()
    await probe.run(recovery_limit, 'recovery', rng,
                    until=lambda: steady(probe.results, healthy, started_at) and health(component) in ('healthy', 'running'))
    recovered = time.monotonic()
    report = {'component': component, 'outage_seconds': outage,
              'success_percent': {'before': baseline,
                                  'outage': rates([r for r in probe.results if r['phase'] == 'outage']),
                                  'recovery': rates([r for r in probe.results if r['phase'] == 'recovery'])},
              'recovered': steady(probe.results, healthy, started_at),
              'seconds_to_steady_after_start': round(recovered - started_at - STEADY, 1),
              'total_disruption_seconds': round(recovered - stopped_at - STEADY, 1),
              'health_after': health(component), 'unpublished_events_before': before_events}
    errors = {}
    for row in probe.results:
        if row['phase'] == 'outage' and not row['ok']:
            errors.setdefault(row['journey'], {}).setdefault(str(row['status']), 0)
            errors[row['journey']][str(row['status'])] += 1
    report['outage_errors'] = errors
    return report


async def settle_orders(probe, token, wait):
    """Final status of every probe order: none may stay stuck once the platform is back."""
    await asyncio.sleep(wait)
    statuses = {}
    async with httpx.AsyncClient(base_url=probe.lt.BASE, timeout=10, trust_env=False) as client:
        for phase, order_id, _key in probe.orders:
            if not order_id:
                continue
            found = None
            for candidate in probe.tokens:
                response = await client.get(f'/api/orders/{order_id}', headers={'Authorization': 'Bearer ' + candidate})
                if response.status_code == 200:
                    found = response.json().get('status')
                    break
            statuses.setdefault(phase, {}).setdefault(str(found), 0)
            statuses[phase][str(found)] += 1
    return statuses


async def main_async(args):
    lt = load_test()
    lt.BASE = args.base
    config = {**dotenv_values(ROOT / '.env')}
    tokens, wid, products = lt.prepare(config, argparse.Namespace(label='spof-drill'))
    admin = lt.login(config, 'ADMIN')
    import random
    rng = random.Random(20261127)
    report = {'measured_at': datetime.now(UTC).isoformat(), 'outage_seconds': args.outage, 'test_warehouse': wid,
              'components': []}
    for component in args.components.split(','):
        # Fresh sessions for each component: access tokens expire during a full run (all journeys needing a
        # session then fail with 401, which is not the outage being measured).
        tokens = [lt.login(config, 'CUSTOMER'), lt.login(config, 'OTHER')]
        admin = lt.login(config, 'ADMIN')
        probe = Probe(lt, tokens, admin, wid, products)
        result = await drill(component, probe, rng, args.outage, args.recovery_limit)
        result['orders'] = await settle_orders(probe, tokens[0], args.settle)
        result['unpublished_events_after'] = unpublished_events()
        report['components'].append(result)
        print(json.dumps({k: result[k] for k in ('component', 'success_percent', 'seconds_to_steady_after_start',
                                                 'orders', 'unpublished_events_before', 'unpublished_events_after')}),
              file=sys.stderr, flush=True)
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--components', default=','.join(DEFAULT))
    parser.add_argument('--outage', type=int, default=60)
    parser.add_argument('--recovery-limit', type=int, default=300)
    parser.add_argument('--settle', type=int, default=30, help='seconds before reading the probe orders back')
    parser.add_argument('--base', default='http://127.0.0.1:8080')
    parser.add_argument('--output', type=Path, default=EVIDENCE / 'drill.json')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(main_async(args))
    return 0


if __name__ == '__main__':
    sys.exit(main())
