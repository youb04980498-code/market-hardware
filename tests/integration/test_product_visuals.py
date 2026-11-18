"""Step 11: product visuals authored in the UnoPim DAM, approved with the product, published by product-sync.

Requires the running platform and completed `python data/seeds/product_visuals.py import` then `approve`.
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


def test_every_approval_binds_its_image_and_every_publication_carries_it(catalogue):
    rows, _ = catalogue
    for product, document in rows:
        current = approved(product)  # raises PimError if the stored approval no longer matches
        if current is not None:
            assert current.get('images'), document['sku']
    with mongo() as client:
        published = client.market_catalog.products
        assert published.count_documents({'sync_state': 'READY'}) == len(rows)
        assert published.count_documents({'sync_state': 'READY', 'images.0.url': {'$exists': False}}) == 0
        sample = published.find_one({'product_id': 1001})
    [image] = sample['images']
    assert image['url'].startswith(f"/media/products/{sample['sku']}/{image['sha256'][:16]}.")


GATEWAY = 'http://127.0.0.1:8080'


def gql(query):
    response = httpx.post(GATEWAY + '/graphql', json={'query': query}, timeout=30, trust_env=False)
    response.raise_for_status()
    return response.json()['data']


def test_published_images_are_served_read_only_and_immutably_by_the_gateway():
    [image] = gql('{product(id:"1001"){images{url alt width height}}}')['product']['images']
    assert image['alt'] and (image['width'], image['height']) == (800, 800)
    with httpx.Client(base_url=GATEWAY, trust_env=False, timeout=30) as http:
        served = http.get(image['url'])
        assert served.status_code == 200 and served.content[8:12] == b'WEBP'
        assert served.headers['content-type'] == 'image/webp'
        assert 'immutable' in served.headers['cache-control']
        assert served.headers['x-content-type-options'] == 'nosniff'
        assert http.put(image['url'], content=b'x').status_code == 405
        assert http.delete(image['url']).status_code == 405
        assert http.get('/media/products/').status_code in {403, 404}
        assert http.get('/media/products/MH-CPU-1001/0000000000000000.webp').status_code == 404


def test_a_dam_file_replaced_after_approval_is_never_published(pim):
    """Swap the DAM file behind an approved product: publication refuses it, the public image is unchanged."""
    from product_sync.media import MediaError, MediaStore, publish_images
    product = pim.product('MH-CPU-1002')
    document = approved(product)
    [image] = document['images']
    original = pim.download(image['asset_id'])
    replacement = (visuals.OUTPUT / 'MH-CPU-1003.webp').read_bytes()
    assert replacement != original
    public = gql('{product(id:"1002"){images{url}}}')['product']['images'][0]['url']

    def reupload(data):
        pim.request('POST', 'assets/reupload', data={'asset_id': str(image['asset_id'])},
                    files={'file': ('MH-CPU-1002.webp', data, 'image/webp')})

    reupload(replacement)
    try:
        assert pim.download(image['asset_id']) == replacement
        with pytest.raises(MediaError, match='does not match its approval'):
            publish_images(document, pim.download, MediaStore.from_env())
        with httpx.Client(base_url=GATEWAY, trust_env=False, timeout=30) as http:
            assert http.get(public).content == original
    finally:
        reupload(original)
    assert pim.download(image['asset_id']) == original


def test_the_dam_api_refuses_anonymous_access():
    response = httpx.get('http://127.0.0.1:8000/api/v1/rest/assets', headers={'Accept': 'application/json',
                         'Host': 'localhost:8000'}, trust_env=False, timeout=30)
    assert response.status_code == 401
