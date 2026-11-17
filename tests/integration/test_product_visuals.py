"""Step 11b: product visuals authored in the UnoPim DAM and linked to every PIM product.

Requires the running platform and a completed `python data/seeds/product_visuals.py import`.
"""
import importlib.util
import subprocess
import sys

import httpx
import pytest

from catalog_service.core.config import mongo
from product_sync.pim import ROOT, UnoPim, approved

spec = importlib.util.spec_from_file_location('product_visuals', ROOT / 'data/seeds/product_visuals.py')
visuals = importlib.util.module_from_spec(spec)
sys.modules['product_visuals'] = visuals
spec.loader.exec_module(visuals)


@pytest.fixture(scope='module')
def pim():
    client = UnoPim()
    yield client
    client.close()


@pytest.fixture(scope='module')
def catalogue(pim):
    return visuals.pim_documents(pim), {str(v): k for k, v in visuals.existing_assets(pim).items()}


def test_every_pim_product_links_exactly_its_own_visual(catalogue):
    rows, assets = catalogue
    assert rows
    for product, document in rows:
        ids = visuals.linked_ids(product)
        assert len(ids) == 1, document['sku']
        assert assets.get(ids[0]) == visuals.file_name(document), document['sku']


def pim_sql(query):
    """Read-only query on the PIM database (the DAM REST API does not expose per-asset tags)."""
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'unopim-pgsql', 'sh', '-c',
                             'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$0"', query],
                            cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def test_visuals_are_filed_by_category_and_tagged_as_illustrations(pim, catalogue):
    rows, _ = catalogue
    for product, document in (rows[0], rows[-1]):
        asset = pim.request('GET', 'assets/' + visuals.linked_ids(product)[0])['data']['asset']
        label = visuals.CATEGORIES[document['category']][0]
        assert asset['path'] == f"assets/Root/Produits/{label}/{visuals.file_name(document)}"
        assert asset['mime_type'] == 'image/webp'
        assert any(r['type'] == 'product' and r['related_field'] == visuals.ATTRIBUTE for r in asset['resources'])
    names = "','".join(visuals.TAGS)
    untagged = pim_sql("SELECT count(*) FROM dam_assets a WHERE a.path LIKE 'assets/Root/Produits/%' AND "
                       f"(SELECT count(*) FROM dam_asset_tag x JOIN dam_tags t ON t.id = x.tag_id "
                       f"WHERE x.asset_id = a.id AND t.name IN ('{names}')) < {len(visuals.TAGS)}")
    assert untagged == '0'


def test_linking_visuals_left_every_approval_and_publication_intact(catalogue):
    rows, _ = catalogue
    for product, _document in rows:
        approved(product)  # raises PimError if the linked visual had changed the approved content
    with mongo() as client:
        published = client.market_catalog.products
        assert published.count_documents({'images': {'$exists': True}}) == 0
        assert published.count_documents({'sync_state': 'READY'}) == len(rows)


def test_the_dam_api_refuses_anonymous_access():
    response = httpx.get('http://127.0.0.1:8000/api/v1/rest/assets', headers={'Accept': 'application/json',
                         'Host': 'localhost:8000'}, trust_env=False, timeout=30)
    assert response.status_code == 401
