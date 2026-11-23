"""Reverse ETL (step 18, ADR 0025): best sellers computed in the lakehouse, written back to the PIM.

The analytical platform knows what sells; the storefront did not. This job reads the current release of
the lakehouse (DuckDB, read-only MinIO account), ranks each category's products by units sold over the
30 days before the release snapshot, and writes the top 10 back to UnoPim -- the catalogue's source of
truth (ADR 0002) -- as `mh_bestseller` and `mh_sales_rank`. product-sync then publishes them like any
other approved revision: nothing is ever written to MongoDB directly.

Guard rails:
- only a fresh release (REVERSE_ETL_MAX_AGE_HOURS, default 24 h) whose financial reconciliation PASSED
  is pushed (RELEASE_TOO_OLD, RECONCILIATION_NOT_PASSED);
- only the two attributes change, as a new approved revision -- and only on products whose current
  approval is valid: a product with an edit awaiting review is skipped, so no unreviewed content is
  ever published along with the ranking;
- only changed values are written (a second run writes nothing);
- at most --max-changes products per run (REVERSE_ETL_TOO_MANY_CHANGES), against a ranking bug
  rewriting the whole catalogue;
- one run at a time (REVERSE_ETL_ALREADY_ACTIVE, a Redis lock);
- nothing is written before the shop serves the two fields (SHOP_NOT_READY): written first, the values
  were refused by a product-sync still running the former code (step 18 incident, see the evidence);
- --dry-run prints the plan and writes nothing.

    docker compose --profile reverse-etl run --rm reverse-etl [--dry-run] [--wait-seconds 120]
Prints one JSON report; exit code 0 on success, 1 on a refusal or failure.
"""
import argparse
import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from product_sync.pim import (
    BESTSELLER,
    SALES_RANK,
    PimError,
    approved,
    digest,
    now,
    to_document,
    validate,
)

LOG = logging.getLogger('reverse-etl')
TOP = 10
WINDOW_DAYS = 30
LOCK_KEY = 'reverse-etl:bestsellers:lock'
TOO_OLD, NOT_RECONCILED = 'RELEASE_TOO_OLD', 'RECONCILIATION_NOT_PASSED'
TOO_MANY, ACTIVE = 'REVERSE_ETL_TOO_MANY_CHANGES', 'REVERSE_ETL_ALREADY_ACTIVE'
NOT_READY = 'SHOP_NOT_READY'
REFUSALS = {TOO_OLD, NOT_RECONCILED, TOO_MANY, ACTIVE, NOT_READY}

RELEASE_SQL = """SELECT r.release_id, r.snapshot_at,
        json_extract_string(m.document, '$.reconciliation.status') AS reconciliation
    FROM current_release c JOIN releases r USING (release_id)
    LEFT JOIN delta_scan('s3://{bucket}/consumption/manifests') m USING (release_id)"""
SALES_SQL = """WITH snapshot AS (SELECT CAST(max(snapshot_at) AS DATE) AS day FROM releases),
    sales AS (
        SELECT p.product_id, any_value(p.category) AS category, sum(p.units_sold) AS units,
               sum(p.net_cents) AS net_cents
        FROM product_performance p, snapshot s
        WHERE CAST(p.date AS DATE) <= s.day AND CAST(p.date AS DATE) > s.day - to_days(CAST($window AS INTEGER))
          AND p.category <> 'UNKNOWN'
        GROUP BY p.product_id)
    SELECT product_id, category, units, net_cents, rank FROM (
        SELECT *, row_number() OVER (PARTITION BY category ORDER BY units DESC, net_cents DESC, product_id) AS rank
        FROM sales WHERE units > 0)
    WHERE rank <= $top ORDER BY category, rank"""


def setting(name, default):
    from catalog_service.core.config import settings
    return settings().get(name, default)


def check_release(release, at, max_age_hours):
    """Refuse a stale or unreconciled release: the shop must not be steered by wrong or old figures."""
    snapshot = release['snapshot_at']
    if snapshot.tzinfo is None:
        snapshot = snapshot.replace(tzinfo=UTC)
    age_hours = (at - snapshot).total_seconds() / 3600
    if age_hours > max_age_hours:
        raise RuntimeError(TOO_OLD)
    if release.get('reconciliation') != 'PASS':
        raise RuntimeError(NOT_RECONCILED)
    return round(age_hours, 2)


def desired(top_rows):
    """{product_id: rank} of the best sellers (rank 1 = best of its category)."""
    return {int(row['product_id']): int(row['rank']) for row in top_rows}


def current(common):
    flag = common.get(BESTSELLER)
    rank = common.get(SALES_RANK)
    return (flag in (True, 1, '1', 'true'), str(rank) if rank not in (None, '') else '')


def plan(products, best):
    """(changes, skipped): the PIM products whose best-seller values differ from the ranking."""
    changes, skipped = [], []
    for product in products:
        common = product.get('values', {}).get('common', {})
        if 'mh_product_id' not in common:
            continue
        product_id = int(common['mh_product_id'])
        flag, rank = current(common)
        if product_id in best:
            target = (True, str(best[product_id]))
        elif flag or rank:
            target = (False, '')                  # a former best seller loses its badge
        else:
            continue                              # never touched, not a best seller: nothing to write
        if (flag, rank) == target and common.get(BESTSELLER) not in (None, ''):
            continue
        try:
            eligible = approved(product) is not None
        except PimError:
            eligible = False
        if not eligible:
            skipped.append({'sku': product['sku'], 'product_id': product_id, 'reason': 'APPROVAL_NOT_CURRENT'})
            continue
        changes.append({'sku': product['sku'], 'product_id': product_id, 'product': product,
                        'values': {BESTSELLER: 'true' if target[0] else 'false', SALES_RANK: target[1]}})
    return changes, skipped


def revision(product, values):
    """PIM values of a new approved revision that changes only the best-seller attributes."""
    document = to_document(product)
    version = document['publication_version'] + 1
    changes = {'mh_source_revision': str(document['source_revision'] + 1),
               'mh_source_version': f"{document['sku']}-sales-v{version}",
               'mh_publication_version': str(version), 'mh_published_at': now(), **values}
    common = product['values']['common']
    revised = {**product, 'values': {**product['values'], 'common': {**common, **changes}}}
    changes.update(mh_approval_status='APPROVED', mh_approved_hash=digest(validate(to_document(revised))))
    return changes


def ensure_attributes(pim):
    """mh_bestseller (boolean) and mh_sales_rank (text) in the general group of every Market Hardware family."""
    for code, kind, label in ((BESTSELLER, 'boolean', 'Best seller (analytics)'),
                              (SALES_RANK, 'text', 'Sales rank in category (analytics)')):
        pim.ensure('attributes', code, {'code': code, 'type': kind, 'labels': {'en_US': label},
                                        'value_per_locale': False, 'value_per_channel': False,
                                        'is_required': False, 'is_unique': False})
    page = pim.request('GET', 'families', params={'limit': 100}) or {}
    for family in page.get('data', []):
        if not family['code'].startswith('mh_'):
            continue
        general = next((g for g in family['attribute_groups'] if g['code'] == 'mh_general'), None)
        if general is None:
            continue
        present = {a['code'] for a in general['custom_attributes']}
        missing = [c for c in (BESTSELLER, SALES_RANK) if c not in present]
        for code in missing:
            general['custom_attributes'].append({'code': code, 'position': len(general['custom_attributes']) + 1})
        if missing:
            pim.request('PUT', 'families/' + family['code'],
                        json={'labels': family['labels'], 'attribute_groups': family['attribute_groups']})


class Lock:
    """One run at a time: a Redis key with an expiry, released only by its owner."""

    def __init__(self, url, ttl=1800):
        import redis
        self.client, self.token, self.ttl = redis.Redis.from_url(url, socket_timeout=3), uuid.uuid4().hex, ttl

    def __enter__(self):
        if not self.client.set(LOCK_KEY, self.token, nx=True, ex=self.ttl):
            raise RuntimeError(ACTIVE)
        return self

    def __exit__(self, *exc):
        if self.client.get(LOCK_KEY) == self.token.encode():
            self.client.delete(LOCK_KEY)


def ranking(top=TOP):
    """(release, top rows) from the lakehouse current release."""
    from market_lakehouse.sql import BUCKET, connect
    con = connect()
    names = ('release_id', 'snapshot_at', 'reconciliation')
    release = dict(zip(names, con.execute(RELEASE_SQL.format(bucket=BUCKET)).fetchone(), strict=True))
    result = con.execute(SALES_SQL, {'window': WINDOW_DAYS, 'top': top})
    columns = [d[0] for d in result.description]
    return release, [dict(zip(columns, row, strict=True)) for row in result.fetchall()]


def shop_ready(url, post=None):
    """True when the catalogue GraphQL API serves bestseller and salesRank (the readers are deployed)."""
    import httpx
    post = post or (lambda body: httpx.post(url, json=body, timeout=10, trust_env=False).json())
    try:
        fields = post({'query': '{__type(name:"Product"){fields{name}}}'})['data']['__type']['fields']
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return False
    return {'bestseller', 'salesRank'} <= {f['name'] for f in fields}


def wait_published(changes, seconds, url):
    """Seconds until GraphQL serves every written value (lake -> PIM -> product-sync -> shop), or None.

    A transient failure of the API (a restart) counts as not published yet, never as an error."""
    import httpx
    expected = {str(c['product_id']): c['values'][BESTSELLER] == 'true' for c in changes}
    began = time.monotonic()
    query = 'query($id:ID!){product(productId:$id){bestseller salesRank}}'
    while time.monotonic() - began < seconds:
        pending = 0
        for product_id, flag in expected.items():
            try:
                data = httpx.post(url, json={'query': query, 'variables': {'id': product_id}}, timeout=10,
                                  trust_env=False).json().get('data') or {}
            except (httpx.HTTPError, ValueError):
                data = {}
            if (data.get('product') or {}).get('bestseller') != flag:
                pending += 1
        if not pending:
            return round(time.monotonic() - began, 1)
        time.sleep(2)
    return None


def run(dry_run=False, max_changes=200, max_age_hours=24.0, wait_seconds=0, top=TOP):
    from product_sync.pim import UnoPim
    began = time.monotonic()
    report = {'started_at': datetime.now(UTC).isoformat(), 'dry_run': dry_run, 'window_days': WINDOW_DAYS, 'top': top}
    url = setting('CATALOG_GRAPHQL_URL', 'http://catalog-graphql:8080/graphql')
    with Lock(setting('CATALOG_REDIS_URL', 'redis://redis:6379/0')):
        release, best = ranking(top)
        report['release'] = {'release_id': release['release_id'], 'snapshot_at': str(release['snapshot_at']),
                             'reconciliation': release['reconciliation'],
                             'age_hours': check_release(release, datetime.now(UTC), max_age_hours)}
        report['best_sellers'] = len(best)
        if not dry_run and not shop_ready(url):
            raise RuntimeError(NOT_READY)
        report['ranked_at_s'] = round(time.monotonic() - began, 1)
        pim = UnoPim()
        try:
            if not dry_run:
                ensure_attributes(pim)
            products = list(pim.products())
            changes, skipped = plan(products, desired(best))
            report.update(pim_products=len(products), changes=len(changes), skipped=skipped,
                          promoted=sum(c['values'][BESTSELLER] == 'true' for c in changes),
                          demoted=sum(c['values'][BESTSELLER] == 'false' for c in changes))
            if len(changes) > max_changes:
                raise RuntimeError(TOO_MANY)
            report['planned'] = [{'sku': c['sku'], **c['values']} for c in changes[:50]]
            if not dry_run:
                for change in changes:
                    pim.patch(change['sku'], revision(change['product'], change['values']))
                report['written'] = len(changes)
        finally:
            pim.close()
    report['seconds'] = round(time.monotonic() - began, 1)
    if wait_seconds and changes and not dry_run:
        report['published_in_shop_s'] = wait_published(changes, wait_seconds, url)
    return report


def main(argv=None):
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dry-run', action='store_true', help='print the plan, write nothing')
    parser.add_argument('--max-changes', type=int, default=200)
    parser.add_argument('--max-age-hours', type=float, default=float(setting('REVERSE_ETL_MAX_AGE_HOURS', '24')))
    parser.add_argument('--wait-seconds', type=int, default=0, help='measure the delay until the shop serves it')
    parser.add_argument('--top', type=int, choices=range(1, TOP + 1), default=TOP, metavar='1..10',
                        help='best sellers per category (the shop and the Mongo validator accept ranks 1..10)')
    args = parser.parse_args(argv)
    try:
        report = run(args.dry_run, args.max_changes, args.max_age_hours, args.wait_seconds, args.top)
    except RuntimeError as exc:
        if str(exc) in REFUSALS:
            print(json.dumps({'status': 'REFUSED', 'error': str(exc)}))
            return 1
        raise
    print(json.dumps({'status': 'COMPLETE', **report}, indent=2, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main())
