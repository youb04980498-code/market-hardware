"""Step 13: data contracts -- shape, drift, versioning, verdicts, and the catalogue pagination fix."""
import copy

import pytest

from market_analytics.data_contracts import (
    ContractError,
    check_all,
    check_compatibility,
    check_fields,
    check_shape,
    load_contracts,
    snapshot,
    verdict,
)
from market_lakehouse import source

CONTRACTS = load_contracts()


def contract(cid='catalog.products'):
    return copy.deepcopy(CONTRACTS[cid])


def test_the_repository_contracts_pass_and_match_what_was_published():
    assert set(CONTRACTS) == {'catalog.products', 'orders.curated', 'analytics.release', 'clickstream.events'}
    assert check_all() == []


def test_a_field_missing_from_the_interface_is_drift():
    broken = contract()
    broken['interfaces'][0]['fields'].append({'name': 'stockLevel', 'type': 'Int!'})
    assert any('stockLevel is not in graphql' in p for p in check_fields(broken))


def test_a_retyped_field_is_drift():
    broken = contract('orders.curated')
    broken['interfaces'][0]['fields'][0]['type'] = 'string'
    assert check_fields(broken) == ['orders.curated: field order_id is long, contract says string']


def test_removing_a_published_field_needs_a_new_major_version():
    published = snapshot(CONTRACTS)
    changed = contract()
    changed['interfaces'][0]['fields'] = [f for f in changed['interfaces'][0]['fields'] if f['name'] != 'images']
    changed['version'] = '1.1.0'
    [problem] = check_compatibility(changed, published)
    assert 'breaking change (graphql:Product:images) needs version 2.0.0 and 30 days of notice' in problem
    changed['version'] = '2.0.0'
    assert check_compatibility(changed, published) == []


def test_versions_never_go_backwards_and_additions_bump_the_minor():
    published = snapshot(CONTRACTS)
    older = contract()
    older['version'] = '0.9.0'
    assert any('< published' in p for p in check_compatibility(older, published))
    added = contract()
    added['interfaces'][0]['fields'].append({'name': 'description', 'type': 'String!'})
    assert check_compatibility(added, published) == ['catalog.products: fields added, bump the minor version']
    major, minor, _ = (int(part) for part in added['version'].split('.'))
    added['version'] = f'{major}.{minor + 1}.0'          # the next minor of whatever is published
    assert check_compatibility(added, published) == []


@pytest.mark.parametrize('mutate', [
    lambda c: c['versioning'].update(breaking_change_notice_days=7),
    lambda c: c.pop('owner'),
    lambda c: c['guarantees'][0].update(unit='minutes'),
    lambda c: c.update(version='v1'),
    lambda c: c['interfaces'][0].pop('type'),
], ids=['notice-under-30-days', 'no-owner', 'unknown-unit', 'not-semver', 'graphql-without-type'])
def test_malformed_contracts_are_refused(mutate):
    broken = contract()
    mutate(broken)
    with pytest.raises(ContractError):
        check_shape(broken)


@pytest.mark.parametrize('unit,threshold,measured,expected', [
    ('seconds', 120, 0, 'PASS'), ('seconds', 120, 121, 'FAIL'),
    ('percent', 95, 95, 'PASS'), ('percent', 95, 5.91, 'FAIL'),
    ('count', 0, 0, 'PASS'), ('count', 0, 1, 'FAIL'),
    ('boolean', 1, True, 'PASS'), ('boolean', 1, False, 'FAIL'),
    ('seconds', 120, None, 'FAIL'),
])
def test_guarantee_verdicts(unit, threshold, measured, expected):
    assert verdict({'unit': unit, 'threshold': threshold}, measured) == expected


class Page:
    def __init__(self, items, more):
        self.payload = {'data': {'products': {'items': items, 'hasNext': more}}}

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_catalogue_classification_reads_every_page():
    pages = {1: Page([{'productId': '1'}], True), 2: Page([{'productId': '2'}], True), 3: Page([{'productId': '3'}], False)}
    requested = []

    def post(body):
        requested.append(body['variables']['p'])
        return pages[body['variables']['p']]
    assert [i['productId'] for i in source.catalog_classification(post)] == ['1', '2', '3']
    assert requested == [1, 2, 3]


def test_a_catalogue_that_never_ends_is_refused(monkeypatch):
    monkeypatch.setattr(source, 'CATALOG_MAX_PAGES', 3)
    with pytest.raises(RuntimeError, match='TOO_MANY_PAGES'):
        source.catalog_classification(lambda body: Page([{'productId': '1'}], True))
