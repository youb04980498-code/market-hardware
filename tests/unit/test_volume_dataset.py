"""Volume dataset (data/volume): determinism, business invariants and PIM round trip. No database needed."""
import copy
import csv
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import unquote

import pytest

from catalog_service.services.compatibility import valid_pair
from product_sync.pim import ROOT, UnoPim, approved, validate

SCALE = '0.05'
spec = importlib.util.spec_from_file_location('volume_generate', ROOT / 'data/volume/generate.py')
generator = importlib.util.module_from_spec(spec)
sys.modules['volume_generate'] = generator
spec.loader.exec_module(generator)


def rows(folder, name):
    with (folder / name).open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream))


@pytest.fixture(scope='module')
def dataset(tmp_path_factory):
    folder = tmp_path_factory.mktemp('volume')
    manifest = generator.main(['--scale', SCALE, '--out', str(folder)])
    products = json.loads((folder / 'catalog/products.json').read_text(encoding='utf-8'))
    return folder, manifest, {p['product_id']: p for p in products}


def test_generation_is_deterministic(dataset, tmp_path):
    _, manifest, _ = dataset
    again = generator.main(['--scale', SCALE, '--out', str(tmp_path)])
    assert again['files'] == manifest['files']


def test_identifiers_never_overlap_the_tracked_fixtures(dataset):
    folder, _, products = dataset
    fixtures = json.loads((ROOT / 'data/catalog/mongodb_products.json').read_text())
    assert min(products) > max(p['product_id'] for p in fixtures)
    assert min(int(r['order_id']) for r in rows(folder, 'postgres/orders.csv')) >= generator.ORDER_ID_START
    assert all(int(r['customer_id']) >= generator.CUSTOMER_ID_START for r in rows(folder, 'postgres/customers.csv'))
    assert {int(r['warehouse_id']) for r in rows(folder, 'postgres/warehouses.csv')} == {101, 102, 103, 104}


def test_every_product_satisfies_the_catalogue_validator(dataset):
    _, _, products = dataset
    for product in products.values():
        validate(dict(product, source_system='UnoPim', source_revision=1, description=''))
    skus = [p['sku'] for p in products.values()]
    assert len(set(skus)) == len(skus)


class InMemoryPim(UnoPim):
    """Minimal UnoPim REST double: stores the payloads the real adapter sends."""

    def __init__(self):
        self.store, self.calls = {}, Counter()

    def close(self):
        pass

    def request(self, method, path, **kwargs):
        self.calls[method] += 1
        if method == 'POST' and path == 'products':
            body = kwargs['json']
            common = dict(body['values']['common'])
            sku = common.pop('sku')
            self.store[sku] = {'sku': sku, 'status': body['status'], 'values': {'common': common}}
            return {}
        sku = unquote(path.removeprefix('products/'))
        if method == 'GET':
            return copy.deepcopy(self.store.get(sku))
        if method == 'PATCH':
            self.store[sku]['values']['common'].update(kwargs['json']['values']['common'])
            return {}
        raise AssertionError(method + ' ' + path)


def test_volume_catalogue_round_trips_through_pim_approval(dataset):
    folder, _, products = dataset
    pim = InMemoryPim()
    created, skipped = pim.import_volume(path=folder / 'catalog/products.json')
    assert (created, skipped) == (len(products), 0)
    for record in pim.store.values():
        document = approved(record)  # what product-sync publishes
        source = products[document['product_id']]
        for key in ['sku', 'name', 'brand', 'category', 'price_cents', 'active', 'attributes', 'published_at']:
            assert document[key] == source[key], key
    # Restartable: a second run creates nothing.
    assert pim.import_volume(path=folder / 'catalog/products.json') == (0, len(products))


def test_compatibility_edges_are_valid_and_only_between_active_products(dataset):
    folder, _, products = dataset
    edges = rows(folder, 'neo4j/compatibility_edges.csv')
    assert edges
    for edge in edges:
        a, b = products[int(edge['from_id'])], products[int(edge['to_id'])]
        assert a['active'] and b['active']
        assert valid_pair(edge['type'], a, b)
        assert edge['provenance'] == 'volume_rule_engine_v1'


def test_orders_payments_invoices_and_stock_are_consistent(dataset):
    folder, _, products = dataset
    orders = {int(r['order_id']): r for r in rows(folder, 'postgres/orders.csv')}
    lines = defaultdict(list)
    for line in rows(folder, 'postgres/order_items.csv'):
        lines[int(line['order_id'])].append(line)
    payments = defaultdict(list)
    for payment in rows(folder, 'postgres/payments.csv'):
        payments[int(payment['order_id'])].append(payment)
    stock = {(int(r['product_id']), int(r['warehouse_id'])) for r in rows(folder, 'postgres/stock.csv')}
    for order_id, order in orders.items():
        assert lines[order_id], 'every order has lines'
        subtotal = sum(int(l['quantity']) * int(l['unit_price_cents']) for l in lines[order_id])
        assert int(order['total_cents']) == subtotal - int(order['discount_cents'])
        assert len({l['product_id'] for l in lines[order_id]}) == len(lines[order_id])
        for line in lines[order_id]:
            assert (int(line['product_id']), int(line['warehouse_id'])) in stock
            assert line['sku'] == products[int(line['product_id'])]['sku']
            assert 0 < int(line['unit_price_cents']) <= products[int(line['product_id'])]['price_cents']
        final = [p['status'] for p in payments[order_id]]
        expected = {'PAID': 'SUCCEEDED', 'SHIPPED': 'SUCCEEDED', 'DELIVERED': 'SUCCEEDED',
                    'REFUNDED': 'REFUNDED', 'PAYMENT_FAILED': 'FAILED'}.get(order['status'])
        assert (final[-1] if final else None) == expected
        assert all(p['status'] == 'FAILED' for p in payments[order_id][:-1])
        assert all(int(p['amount_cents']) == int(order['total_cents']) for p in payments[order_id])
        assert order['updated_at'] >= order['created_at']
    eligible = {p['payment_id'] for ps in payments.values() for p in ps if p['status'] in ('SUCCEEDED', 'REFUNDED')}
    invoices = rows(folder, 'postgres/invoices.csv')
    assert {i['payment_id'] for i in invoices} == eligible
    assert len({i['invoice_number'] for i in invoices}) == len(invoices)


def test_promotion_codes_follow_the_database_rules(dataset):
    """Historical redemptions satisfy every migration 016 rule, so the audited import accepts them."""
    folder, manifest, _ = dataset
    codes = {int(c['code_id']): c for c in rows(folder, 'postgres/promo_codes.csv')}
    orders = {int(r['order_id']): r for r in rows(folder, 'postgres/orders.csv')}
    subtotals = defaultdict(int)
    for line in rows(folder, 'postgres/order_items.csv'):
        subtotals[int(line['order_id'])] += int(line['quantity']) * int(line['unit_price_cents'])
    redemptions = rows(folder, 'postgres/promo_redemptions.csv')
    assert redemptions and len({r['order_id'] for r in redemptions}) == len(redemptions)  # one code per order
    active = Counter()
    seen = set()
    for r in redemptions:
        code, order = codes[int(r['code_id'])], orders[int(r['order_id'])]
        discount, subtotal = int(r['discount_cents']), subtotals[int(r['order_id'])]
        assert int(order['discount_cents']) == discount > 0
        assert int(order['customer_id']) == int(r['customer_id'])
        assert code['starts_at'] <= order['created_at'] < code['ends_at']
        assert subtotal >= int(code['min_subtotal_cents'])
        cap = subtotal * int(code['value']) // 100 if code['kind'] == 'PERCENT' else min(int(code['value']), subtotal)
        assert discount == cap
        released = order['status'] in ('PAYMENT_FAILED', 'CANCELLED', 'REFUNDED')
        assert (r['status'] == 'RELEASED') == released == bool(r['released_at'])
        if not released:
            key = (r['code_id'], r['customer_id'])
            assert key not in seen, 'once per customer among active uses'
            seen.add(key)
            active[int(r['code_id'])] += 1
    for code_id, uses in active.items():
        assert not codes[code_id]['max_uses'] or uses <= int(codes[code_id]['max_uses'])
    without = [o for o in orders.values() if o['order_id'] not in {r['order_id'] for r in redemptions}]
    assert all(o['discount_cents'] == '0' for o in without)
    assert {name for name in manifest['promotions']} == {c['code'] for c in codes.values()}


def test_black_friday_is_the_peak_and_one_warehouse_is_near_saturation(dataset):
    folder, manifest, _ = dataset
    busiest = manifest['busiest_days'][0]
    assert busiest['event'] == 'Black Friday'
    assert busiest['orders'] >= 5 * manifest['average_orders_per_day']
    used = Counter()
    for row in rows(folder, 'postgres/stock.csv'):
        used[int(row['warehouse_id'])] += int(row['quantity'])
    utilisation = {int(w['warehouse_id']): used[int(w['warehouse_id'])] / int(w['capacity_units'])
                   for w in rows(folder, 'postgres/warehouses.csv')}
    assert [w for w, u in utilisation.items() if u > 0.9] == [104]
    scenario = json.loads((folder / 'scenarios/black-friday.json').read_text(encoding='utf-8'))
    assert date.fromisoformat(scenario['date']).weekday() == 4  # a Friday
    assert sum(scenario['hourly_orders']) == scenario['expected_orders']
    assert all(d['deal_price_cents'] < d['regular_price_cents'] for d in scenario['hot_deals'])


def test_complete_pc_builds_are_pairwise_compatible(dataset):
    folder, manifest, products = dataset
    lines = defaultdict(list)
    for line in rows(folder, 'postgres/order_items.csv'):
        lines[int(line['order_id'])].append(products[int(line['product_id'])])
    builds = [parts for parts in lines.values() if len(parts) == 8 and len({p['category'] for p in parts}) == 8]
    assert len(builds) == manifest['complete_pc_builds'] > 0
    for parts in builds:
        by = {p['category']: p for p in parts}
        for relation, (left, right, _) in generator.RULES.items():
            assert valid_pair(relation, by[left], by[right]), relation
        assert by['PSU']['attributes']['wattage_w'] >= by['CPU']['attributes']['tdp_w'] + by['GPU']['attributes']['board_power_w'] + 150


def test_french_sales_calendar():
    events = generator.calendar_events(date(2025, 11, 1), date(2026, 10, 31))
    assert events[date(2025, 11, 28)]['label'] == 'Black Friday'
    assert events[date(2025, 12, 1)]['label'] == 'Cyber Monday'
    assert events[date(2026, 1, 7)]['label'] == "Soldes d'hiver"     # 2nd Wednesday is the 14th -> 1st Wednesday
    assert events[date(2026, 6, 24)]['label'] == "Soldes d'ete"      # last Wednesday of June
    assert date(2026, 1, 7).weekday() == date(2026, 6, 24).weekday() == 2


def test_curated_real_catalogue_keeps_only_priced_useful_products():
    with (ROOT / 'data/volume/catalog_real.csv').open(encoding='utf-8', newline='') as stream:
        catalogue = list(csv.DictReader(stream))
    assert len(catalogue) > 1500
    allowed_sockets = {'AM4', 'AM5', 'LGA1200', 'LGA1700'}
    names = set()
    for row in catalogue:
        assert float(row['price_eur']) > 0
        assert row['source'].startswith('kaggle:')
        assert row['name'].lower() not in names
        names.add(row['name'].lower())
        attributes = json.loads(row['attributes_json'])
        document = {'product_id': 1, 'sku': 'X', 'name': row['name'], 'brand': row['brand'] or 'unknown',
                    'category': row['category'], 'price_cents': 100, 'currency': 'EUR', 'active': True,
                    'attributes': attributes, 'publication_version': 1, 'source_version': 'v1', 'source_revision': 1,
                    'published_at': '2025-10-12T08:00:00+00:00', 'source_system': 'UnoPim', 'description': '',
                    'validation_status': 'APPROVED', 'technical_validation_version': 'rules-v3-1'}
        validate(document)
        if 'socket' in attributes:
            assert attributes['socket'] in allowed_sockets
        if 'memory_type' in attributes:
            assert attributes['memory_type'] in ('DDR4', 'DDR5')
        assert set(filter(None, row['derived'].split(';'))) <= set(attributes)
    assert {row['category'] for row in catalogue} == set(generator.CATEGORY_DEMAND)


def test_synthetic_catalogue_remains_available(tmp_path):
    manifest = generator.main(['--catalog', 'synthetic', '--scale', SCALE, '--out', str(tmp_path)])
    assert manifest['products_by_origin'] == {'synthetic': manifest['counts']['products']}
