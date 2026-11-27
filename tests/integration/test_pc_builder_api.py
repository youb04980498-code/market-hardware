"""Step 22 end to end through the gateway (AC-23, AC-25, AC-26, AC-27): POST /api/ai/builds on the real catalogue.

Read-only: the builder never reserves stock, and the checkout is only validated (POST /api/orders/cart/validate),
never placed, so no operational stock is touched.
"""
import sys
from pathlib import Path

import httpx
import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'data/seeds'))
import phase2 as db

BASE = 'http://127.0.0.1:8080'
CONFIG = dotenv_values(ROOT / '.env')
EDGE_RULES = {'CPU_MOTHERBOARD_COMPATIBLE', 'CPU_COOLER_COMPATIBLE', 'MOTHERBOARD_RAM_COMPATIBLE',
              'MOTHERBOARD_CASE_COMPATIBLE', 'MOTHERBOARD_STORAGE_COMPATIBLE', 'GPU_CASE_COMPATIBLE',
              'GPU_PSU_CONNECTORS_COMPATIBLE', 'COOLER_CASE_COMPATIBLE'}


@pytest.fixture(scope='module')
def token():
    response = httpx.post(BASE + '/api/auth/login', json={'username': CONFIG['DEV_CUSTOMER_EMAIL'],
                          'password': CONFIG['DEV_CUSTOMER_PASSWORD']}, timeout=30, trust_env=False)
    response.raise_for_status()
    return response.json()['access_token']


def compose(token, **body):
    response = httpx.post(BASE + '/api/ai/builds', json=body, timeout=90, trust_env=False,
                          headers={'Authorization': 'Bearer ' + token})
    assert response.status_code == 200, response.text
    return response.json()


def catalogue_price(product_id):
    query = 'query($id:ID!){product(productId:$id){priceCents}}'
    data = httpx.post(BASE + '/graphql', json={'query': query, 'variables': {'id': str(product_id)}}, timeout=30,
                      trust_env=False).json()['data']
    return data['product']['priceCents']


@pytest.mark.parametrize(('usage', 'budget'), [('gaming', 80_000), ('gaming', 120_000), ('creation', 250_000),
                                               ('office', 60_000)])
def test_complete_build_within_budget_with_exact_total(token, usage, budget):
    build = compose(token, budget_cents=budget, usage=usage)
    assert build['status'] == 'BUILD'
    categories = {item['category'] for item in build['items']}
    assert categories >= {'CPU', 'MOTHERBOARD', 'RAM', 'SSD', 'PSU', 'CASE', 'COOLER'}
    if usage != 'office':
        assert 'GPU' in categories  # gaming and creation always get a dedicated graphics card
    assert build['total_cents'] == sum(i['unit_price_cents'] * i['quantity'] for i in build['items']) <= budget
    assert build['remaining_cents'] == budget - build['total_cents']
    for item in build['items']:
        assert item['unit_price_cents'] == catalogue_price(item['product_id'])  # current published price


def test_every_part_is_sellable_in_the_one_warehouse(token):
    build = compose(token, budget_cents=120_000)
    with db.pg() as conn:
        rows = conn.execute('''SELECT s.product_id, s.quantity-s.reserved_quantity AS available, w.classification
            FROM inventory.stock s JOIN inventory.warehouses w USING(warehouse_id)
            WHERE s.warehouse_id=%s AND s.product_id = ANY(%s)''',
            (build['warehouse_id'], [i['product_id'] for i in build['items']])).fetchall()
    assert len(rows) == len(build['items'])
    assert all(r['available'] >= 1 and r['classification'] == 'OPERATIONAL' for r in rows)


def test_each_constraint_has_its_proof_and_bios_stays_unknown(token):
    build = compose(token, budget_cents=120_000)
    checks = {c['rule']: c for c in build['compatibility_checks']}
    assert EDGE_RULES <= set(checks)
    assert all(checks[rule]['status'] == 'VALIDATED' and 'Neo4j COMPATIBLE' in checks[rule]['evidence']
               for rule in EDGE_RULES)
    assert checks['POWER_BUDGET']['status'] == 'VALIDATED'
    assert checks['BIOS_VERSION']['status'] == 'UNKNOWN'
    assert build['fully_validated'] is False


def test_same_request_same_build(token):
    first = compose(token, budget_cents=120_000, usage='gaming')
    second = compose(token, budget_cents=120_000, usage='gaming')
    assert first['build_id'] == second['build_id']
    assert first['items'] == second['items']


def test_insufficient_budget_is_explicit_and_its_minimum_is_feasible(token):
    low = compose(token, budget_cents=30_000)
    assert low['status'] == 'no_feasible_build' and low['items'] == [] and low['total_cents'] is None
    minimum = low['alternatives'][0]['total_cents']
    assert any('Budget minimum' in text for text in low['adjustments'])
    exact = compose(token, budget_cents=minimum)
    assert exact['status'] == 'BUILD' and exact['total_cents'] == minimum and exact['remaining_cents'] == 0


def test_checkout_revalidates_prices_and_stock_of_the_build(token):
    build = compose(token, budget_cents=120_000)
    response = httpx.post(BASE + '/api/orders/cart/validate', timeout=60, trust_env=False,
                          headers={'Authorization': 'Bearer ' + token},
                          json={'warehouse_id': build['warehouse_id'],
                                'items': [{'product_id': i['product_id'], 'quantity': 1} for i in build['items']]})
    assert response.status_code == 200
    quote = response.json()
    assert quote['valid'] is True and quote['subtotal_cents'] == build['total_cents']
    # The build is a quote, not a reservation: asking for more than the stock is refused at checkout.
    over = httpx.post(BASE + '/api/orders/cart/validate', timeout=60, trust_env=False,
                      headers={'Authorization': 'Bearer ' + token},
                      json={'warehouse_id': build['warehouse_id'],
                            'items': [{'product_id': build['items'][0]['product_id'], 'quantity': 9999}]})
    assert over.status_code == 422 or over.json().get('valid') is False


def test_authentication_and_validation(token):
    assert httpx.post(BASE + '/api/ai/builds', json={'budget_cents': 120_000}, timeout=30,
                      trust_env=False).status_code == 401
    bad = httpx.post(BASE + '/api/ai/builds', json={'budget_cents': -5}, timeout=30, trust_env=False,
                     headers={'Authorization': 'Bearer ' + token})
    assert bad.status_code == 422


def test_builder_never_writes_to_the_graph(token):
    count = "MATCH ()-[r:COMPATIBLE]->() RETURN count(r) AS n, sum(CASE r.validation_status WHEN 'RULE_VALIDATED' THEN 1 ELSE 0 END) AS v"

    def snapshot():
        result = httpx.post('http://127.0.0.1:7474/db/neo4j/tx/commit', auth=('neo4j', CONFIG['NEO4J_PASSWORD']),
                            json={'statements': [{'statement': count}]}, timeout=60, trust_env=False).json()
        return result['results'][0]['data'][0]['row']

    before = snapshot()
    compose(token, budget_cents=150_000, usage='creation')
    assert snapshot() == before
