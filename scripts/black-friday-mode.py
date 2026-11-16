"""Black Friday mode (step 6b, ADR 0015): prepare the platform before the rush, restore it afterwards.

on   1. stops the analytics worker first (Spark refresh of the whole database: the heaviest non-critical
        load; the analytics API keeps serving its last complete version);
     2. pre-warms the catalogue response cache with the exact requests of the storefront (home, first
        catalogue pages, every category, product pages and compatible parts of the scenario's hot deals);
     3. checks that the catalogue answers from the cache.
off  restarts the analytics worker.

Capacity settings (catalogue workers, checkout slots, pool size) are compose variables, documented in
.env.example; they are not changed here.

Usage (repository root, platform running):
    python scripts/black-friday-mode.py on
    python scripts/black-friday-mode.py off
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8080'
SCENARIO = ROOT / 'data/volume/generated/scenarios/black-friday.json'
# Same strings as ui/src/api/market.ts: the cache key is the exact request body sent by the browser.
FIELDS = ('productId sku name description brand category priceCents currency active attributes publicationVersion '
          'publishedAt validationStatus sourceSystem')
LIST = ('query($search:String,$category:Category,$brand:String,$page:Int!,$pageSize:Int!,$minPriceCents:Int,'
        '$maxPriceCents:Int){products(search:$search,category:$category,brand:$brand,page:$page,pageSize:$pageSize,'
        'minPriceCents:$minPriceCents,maxPriceCents:$maxPriceCents){items{' + FIELDS + '}total page pageSize hasNext}}')
PRODUCT = 'query($id:ID!){product(productId:$id){' + FIELDS + '}}'
COMPATIBLE = ('query($id:ID!){compatibleProducts(productId:$id){product{' + FIELDS + '}rule ruleVersion provenance '
              'validationStatus}}')
CATEGORIES = ['CPU', 'MOTHERBOARD', 'RAM', 'GPU', 'SSD', 'PSU', 'CASE', 'COOLER']


def browser_body(query: str, variables: dict) -> bytes:
    """JSON.stringify({query, variables}) of the storefront: no spaces, non-ASCII kept, key order preserved."""
    return json.dumps({'query': query, 'variables': variables}, separators=(',', ':'), ensure_ascii=False).encode()


def listing(page=1, page_size=12, category=None) -> dict:
    # { page: 1, pageSize: 12, ...variables } in market.ts: page and pageSize keep the first two positions.
    return {'page': page, 'pageSize': page_size, 'search': None, 'category': category, 'brand': None,
            'minPriceCents': None, 'maxPriceCents': None}


def warm_requests(scenario: dict) -> list[bytes]:
    bodies = [browser_body(LIST, listing(1, 4))]  # home page
    bodies += [browser_body(LIST, listing(page)) for page in range(1, 11)]
    bodies += [browser_body(LIST, listing(1, 12, category)) for category in CATEGORIES]
    for deal in scenario.get('hot_deals', []):
        bodies.append(browser_body(PRODUCT, {'id': str(deal['product_id'])}))
        bodies.append(browser_body(COMPATIBLE, {'id': str(deal['product_id'])}))
    return bodies


def compose(*arguments):
    return subprocess.run(['docker', 'compose', '--profile', 'analytics', *arguments], cwd=ROOT, check=False,
                          capture_output=True, text=True).returncode


def warm(bodies: list[bytes]) -> dict:
    outcome = {'warmed': 0, 'failed': 0, 'hits_on_second_pass': 0}
    with httpx.Client(base_url=BASE, timeout=30, trust_env=False) as client:
        for body in bodies:
            response = client.post('/graphql', content=body, headers={'Content-Type': 'application/json'})
            outcome['warmed' if response.status_code == 200 else 'failed'] += 1
        for body in bodies:
            response = client.post('/graphql', content=body, headers={'Content-Type': 'application/json'})
            outcome['hits_on_second_pass'] += response.headers.get('X-Catalog-Cache') == 'hit'
    return outcome


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=['on', 'off'])
    args = parser.parse_args()
    if args.mode == 'off':
        code = compose('up', '-d', '--no-deps', 'analytics-worker')
        print('analytics worker restarted' if code == 0 else 'analytics worker restart FAILED')
        sys.exit(code)
    stopped = compose('stop', 'analytics-worker') == 0
    print('1. analytics worker stopped (analytics API keeps its last complete version)' if stopped
          else '1. analytics worker could not be stopped')
    scenario = json.loads(SCENARIO.read_text(encoding='utf-8')) if SCENARIO.exists() else {}
    bodies = warm_requests(scenario)
    outcome = warm(bodies)
    print(f"2. catalogue cache warmed: {outcome['warmed']}/{len(bodies)} storefront requests"
          f"{', ' + str(outcome['failed']) + ' failed' if outcome['failed'] else ''}")
    print(f"3. served from the cache on a second pass: {outcome['hits_on_second_pass']}/{len(bodies)}")
    sys.exit(0 if outcome['hits_on_second_pass'] == len(bodies) and stopped else 1)


if __name__ == '__main__':
    main()
