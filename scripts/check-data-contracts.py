"""Data contracts of the platform's data products (step 13, ADR 0022).

    python scripts/check-data-contracts.py            # static (CI): shape, fields vs interfaces, versioning
    python scripts/check-data-contracts.py --write    # record the reviewed contracts as published
    python scripts/check-data-contracts.py --live [--label before]   # measure every guarantee on the platform

--live reads the PIM (REST), the published catalogue (MongoDB, read-only account), the served release
(PostgreSQL market_analytics) and the lake (DuckDB lakehouse-sql engine, read-only MinIO account), then
writes docs/evidence/etape13-contrats/live-<label>.json. Exit code 1 when a check or guarantee fails.
"""
import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from market_analytics.data_contracts import (
    PUBLISHED,
    check_all,
    load_contracts,
    snapshot,
    verdict,
)

EVIDENCE = ROOT / 'docs/evidence/etape13-contrats'
EVENT_TYPES = json.loads((ROOT / 'contracts/events/market.clickstream.v1.schema.json').read_text(
    encoding='utf-8'))['properties']['event_type']['enum']


def lake(**queries):
    """One DuckDB run (lakehouse-sql engine) answering several scalar questions at once."""
    statement = 'SELECT ' + ', '.join(f'({sql}) AS {name}' for name, sql in queries.items())
    result = subprocess.run(['docker', 'compose', '--profile', 'sql', 'run', '--rm', 'lakehouse-sql', '--format',
                             'json', statement], cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=300, check=False)
    line = next((line for line in reversed(result.stdout.splitlines()) if line.startswith('{')), None)
    if result.returncode or not line:
        raise RuntimeError('lakehouse-sql failed: ' + (result.stderr or result.stdout)[-400:])
    payload = json.loads(line)
    return dict(zip(payload['columns'], payload['rows'][0], strict=True))


def measure_catalog():
    from dotenv import dotenv_values
    from pymongo import MongoClient

    from product_sync.pim import UnoPim, approved, to_document
    now = datetime.now(UTC)
    pim = UnoPim()
    try:
        expected = {}
        for product in pim.products():
            document = to_document(product)
            if document is not None and approved(product):
                expected[document['sku']] = document
    finally:
        pim.close()
    env = dotenv_values(ROOT / '.env')
    with MongoClient('127.0.0.1', username=env.get('MONGO_CATALOG_READ_USER') or 'market_catalog_read',
                     password=env['MONGO_CATALOG_READ_PASSWORD'], authSource='market_catalog',
                     serverSelectionTimeoutMS=5000) as client:
        published = {d['sku']: d for d in client.market_catalog.products.find(
            {}, {'_id': 0, 'sku': 1, 'publication_version': 1, 'active': 1, 'price_cents': 1, 'images': 1,
                 'sync_state': 1, 'validation_status': 1})}
    waiting = [d for sku, d in expected.items()
               if published.get(sku, {}).get('publication_version', -1) < d['publication_version']]
    ages = [(now - datetime.fromisoformat(str(d['published_at']))).total_seconds()
            for d in waiting]
    active = [d for d in published.values() if d.get('active')]
    return {
        'freshness.publication_lag': round(max(ages), 1) if ages else 0,
        'completeness.price': round(100 * sum(d.get('price_cents', 0) > 0 for d in active) / len(active), 2),
        'completeness.image': round(100 * sum(bool(d.get('images')) for d in active) / len(active), 2),
        'consistency.approved_only': sum(d.get('sync_state') != 'READY' or d.get('validation_status') != 'APPROVED'
                                         for d in published.values()),
        '_context': {'approved_in_pim': len(expected), 'published': len(published), 'active': len(active),
                     'waiting_for_publication': len(waiting)},
    }


def measure_lake_and_release():
    from market_analytics.config import connect
    with connect() as conn:
        row = conn.execute('''SELECT r.release_id, r.snapshot_at, r.document FROM current_release c
            JOIN releases r USING (release_id)''').fetchone()
    served = row['document']['tables']['overview'][0]
    events = ', '.join(f"'{e}'" for e in EVENT_TYPES)
    found = lake(
        lake_orders='SELECT count(*) FROM orders',
        duplicate_orders='SELECT count(*) - count(DISTINCT order_id) FROM orders',
        bad_customer_keys="SELECT count(*) FROM orders WHERE NOT regexp_full_match(customer_key, '[0-9a-f]{64}')",
        id_columns="SELECT count(*) FROM (DESCRIBE history_orders) WHERE column_name ILIKE 'customer_id'",
        lake_order_count='SELECT order_count FROM overview',
        lake_gross='SELECT gross_cents FROM overview',
        lake_net='SELECT net_cents FROM overview',
        classified_percent="SELECT round(100.0 * sum(net_cents) FILTER (WHERE category <> 'UNKNOWN') "
                           '/ nullif(sum(net_cents), 0), 2) FROM product_performance',
        click_lag='SELECT round(epoch(current_timestamp::TIMESTAMP) - epoch(max(event_time)), 1) FROM clickstream',
        bad_event_types=f'SELECT count(*) FROM clickstream WHERE event_type NOT IN ({events})',
    )
    mismatches = sum([found['lake_orders'] != served['order_count'], found['lake_order_count'] != served['order_count'],
                      found['lake_gross'] != served['gross_cents'], found['lake_net'] != served['net_cents']])
    age = (datetime.now(UTC) - row['snapshot_at']).total_seconds()
    return {
        'orders.curated': {
            'consistency.served_totals': mismatches,
            'uniqueness.order_id': found['duplicate_orders'],
            'privacy.pseudonymised': found['bad_customer_keys'] + found['id_columns'],
            '_context': {'release_id': row['release_id'], 'lake_orders': found['lake_orders'],
                         'served_orders': served['order_count']},
        },
        'analytics.release': {
            'freshness.release_age': round(age, 1),
            'consistency.reconciliation': row['document'].get('reconciliation', {}).get('status') == 'PASS',
            'completeness.classified_revenue': found['classified_percent'],
            '_context': {'release_id': row['release_id'], 'snapshot_at': row['snapshot_at'].isoformat()},
        },
        'clickstream.events': {
            'freshness.raw_lag': found['click_lag'],
            'validity.event_types': found['bad_event_types'],
        },
    }


def live(label):
    contracts = load_contracts()
    measured = {'catalog.products': measure_catalog(), **measure_lake_and_release()}
    report = {'measured_at': datetime.now(UTC).isoformat(), 'products': {}}
    failed = 0
    for cid, contract in contracts.items():
        values = measured.get(cid, {})
        rows = []
        for guarantee in contract['guarantees']:
            value = values.get(guarantee['id'])
            status = verdict(guarantee, value)
            failed += status == 'FAIL'
            rows.append({'guarantee': guarantee['id'], 'threshold': guarantee['threshold'],
                         'unit': guarantee['unit'], 'measured': value, 'status': status})
            print(f"{status:4}  {cid:20} {guarantee['id']:34} measured={value} threshold={guarantee['threshold']} "
                  f"{guarantee['unit']}")
        report['products'][cid] = {'version': contract['version'], 'guarantees': rows,
                                   'context': values.get('_context', {})}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f'live-{label}.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                                encoding='utf-8', newline='\n')
    print(f'{failed} guarantee(s) not met; report in {(EVIDENCE / f"live-{label}.json").relative_to(ROOT)}')
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--label', default='after')
    args = parser.parse_args(argv)
    problems = check_all()
    for problem in problems:
        print('FAIL ', problem)
    if problems:
        return 1
    if args.write:
        PUBLISHED.write_text(json.dumps(snapshot(), indent=2, ensure_ascii=False) + '\n', encoding='utf-8',
                             newline='\n')
    print(f'Data contracts (static): PASS ({len(load_contracts())} products)')
    return live(args.label) if args.live else 0


if __name__ == '__main__':
    sys.exit(main())
