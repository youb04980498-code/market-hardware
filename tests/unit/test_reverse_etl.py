"""Step 18: the reverse ETL pushes only fresh, reconciled best sellers, as approved revisions, nothing else."""
import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in ('workers/product-sync', 'workers/reverse-etl', 'services/catalog-service'):
    if str(ROOT / path) not in sys.path:
        sys.path.insert(0, str(ROOT / path))

from reverse_etl import main as job

from product_sync import pim

NOW = datetime(2026, 11, 23, 10, tzinfo=UTC)


FIXTURES = [d for d in __import__('json').loads((ROOT / 'data/catalog/mongodb_products.json').read_text(encoding='utf-8'))
            if d['category'] == 'CPU']


def product(product_id=1001, sku='MH-CPU-1001', **extra):
    """A PIM product built from a real demo CPU, as UnoPim.create authors it, then approved."""
    source = {**FIXTURES[0], 'product_id': product_id, 'sku': sku, 'source_revision': 1, 'publication_version': 1,
              'source_version': f'{sku}-v1', 'published_at': '2026-11-01T00:00:00Z'}
    common = {'mh_' + key: str(source.get(key, '')) for key in pim.COMMON
              if key not in {'approval_status', 'approved_hash'}}
    for key, value in source['attributes'].items():
        common['mh_spec_' + key] = (__import__('json').dumps(value, sort_keys=True) if isinstance(value, (dict, list))
                                    else str(value).lower() if isinstance(value, bool) else str(value))
    common.update(extra)
    item = {'sku': sku, 'status': True, 'values': {'common': common}}
    document = pim.validate(pim.to_document(item))
    common.update(mh_approval_status='APPROVED', mh_approved_hash=pim.digest(document))
    return item


def test_untouched_products_keep_their_document_and_approval_digest():
    # The attributes exist in every family; a product the job never wrote must not change at all.
    before = product()
    digest = pim.digest(pim.to_document(before))
    after = copy.deepcopy(before)
    after['values']['common'].update({pim.BESTSELLER: None, pim.SALES_RANK: ''})
    assert pim.digest(pim.to_document(after)) == digest
    assert pim.approved(after) is not None


@pytest.mark.parametrize('age,reconciliation,error', [
    (timedelta(hours=30), 'PASS', job.TOO_OLD),
    (timedelta(hours=2), 'FAIL', job.NOT_RECONCILED),
    (timedelta(hours=2), None, job.NOT_RECONCILED),
])
def test_stale_or_unreconciled_release_is_refused(age, reconciliation, error):
    release = {'release_id': 'r', 'snapshot_at': NOW - age, 'reconciliation': reconciliation}
    with pytest.raises(RuntimeError, match=error):
        job.check_release(release, NOW, max_age_hours=24)


def test_fresh_reconciled_release_is_accepted():
    release = {'release_id': 'r', 'snapshot_at': (NOW - timedelta(hours=3)).replace(tzinfo=None), 'reconciliation': 'PASS'}
    assert job.check_release(release, NOW, max_age_hours=24) == 3.0


def test_plan_promotes_demotes_and_leaves_everything_else():
    winner, former, other = product(1001), product(1002, 'MH-CPU-1002'), product(1003, 'MH-CPU-1003')
    former['values']['common'].update({pim.BESTSELLER: 'true', pim.SALES_RANK: '1'})
    former['values']['common']['mh_approved_hash'] = pim.digest(pim.to_document(former))
    changes, skipped = job.plan([winner, former, other], {1001: 1})
    assert {c['sku']: c['values'] for c in changes} == {
        'MH-CPU-1001': {pim.BESTSELLER: 'true', pim.SALES_RANK: '1'},
        'MH-CPU-1002': {pim.BESTSELLER: 'false', pim.SALES_RANK: ''}}
    assert skipped == []


def test_a_second_run_writes_nothing():
    item = product(1001)
    changes, _ = job.plan([item], {1001: 1})
    item['values']['common'].update(job.revision(item, changes[0]['values']))
    assert pim.approved(item)['bestseller'] is True
    assert job.plan([item], {1001: 1}) == ([], [])


def test_a_product_with_an_edit_awaiting_review_is_never_published_by_the_job():
    item = product(1001)
    item['values']['common']['mh_price_cents'] = '9900'          # edited in the PIM, not approved yet
    changes, skipped = job.plan([item], {1001: 1})
    assert changes == [] and skipped == [{'sku': 'MH-CPU-1001', 'product_id': 1001, 'reason': 'APPROVAL_NOT_CURRENT'}]


def test_revision_changes_only_the_best_seller_attributes_and_versions():
    item = product(1001)
    values = job.revision(item, {pim.BESTSELLER: 'true', pim.SALES_RANK: '3'})
    assert set(values) == {pim.BESTSELLER, pim.SALES_RANK, 'mh_source_revision', 'mh_source_version',
                           'mh_publication_version', 'mh_published_at', 'mh_approval_status', 'mh_approved_hash'}
    revised = copy.deepcopy(item)
    revised['values']['common'].update(values)
    document = pim.approved(revised)
    assert (document['publication_version'], document['sales_rank']) == (2, 3)
    assert document['price_cents'] == pim.to_document(item)['price_cents']


def test_too_many_changes_are_refused_before_any_write(monkeypatch):
    written = []

    class Pim:

        def products(self):
            return [product(1000 + i, f'MH-CPU-{1000 + i}') for i in range(5)]

        def patch(self, *args):
            written.append(args)

        def ensure(self, *args):
            pass

        def request(self, *args, **kwargs):
            return {'data': []}

        def close(self):
            pass

    release = {'release_id': 'r', 'snapshot_at': datetime.now(UTC), 'reconciliation': 'PASS'}
    monkeypatch.setattr(job, 'ranking', lambda top: (release, [{'product_id': 1000 + i, 'rank': i + 1} for i in range(5)]))
    monkeypatch.setattr(job, 'shop_ready', lambda url: True)
    monkeypatch.setattr(job, 'Lock', lambda url: __import__('contextlib').nullcontext())
    monkeypatch.setattr('product_sync.pim.UnoPim', Pim)
    with pytest.raises(RuntimeError, match=job.TOO_MANY):
        job.run(max_changes=3)
    assert written == []


def test_concurrent_run_is_refused(monkeypatch):
    class Redis:
        def set(self, *args, **kwargs):
            return None                     # the key already exists: another run holds the lock

    lock = job.Lock.__new__(job.Lock)
    lock.client, lock.token, lock.ttl = Redis(), 'me', 60
    with pytest.raises(RuntimeError, match=job.ACTIVE):
        lock.__enter__()


def schema_with(*names):
    return lambda body: {'data': {'__type': {'fields': [{'name': n} for n in names]}}}


def test_shop_still_on_the_former_schema_is_not_ready():
    # The step 18 incident: values written before the readers were deployed were refused by product-sync.
    assert job.shop_ready('http://x', schema_with('sku', 'images')) is False
    assert job.shop_ready('http://x', lambda body: {'data': None}) is False
    assert job.shop_ready('http://x', schema_with('sku', 'bestseller', 'salesRank')) is True


def test_nothing_is_written_while_the_shop_is_not_ready(monkeypatch):
    release = {'release_id': 'r', 'snapshot_at': datetime.now(UTC), 'reconciliation': 'PASS'}
    monkeypatch.setattr(job, 'ranking', lambda top: (release, [{'product_id': 1001, 'rank': 1}]))
    monkeypatch.setattr(job, 'Lock', lambda url: __import__('contextlib').nullcontext())
    monkeypatch.setattr(job, 'shop_ready', lambda url: False)
    monkeypatch.setattr('product_sync.pim.UnoPim', lambda: pytest.fail('the PIM must not even be opened'))
    with pytest.raises(RuntimeError, match=job.NOT_READY):
        job.run()


@pytest.mark.parametrize('field,value', [('sales_rank', 11), ('sales_rank', 0), ('bestseller', 'yes')])
def test_out_of_range_rank_or_non_boolean_flag_is_refused_by_the_validator(field, value):
    document = pim.to_document(product(1001))
    document.update(bestseller=True, sales_rank=1)
    document[field] = value
    with pytest.raises(pim.PimError):
        pim.validate(document)
