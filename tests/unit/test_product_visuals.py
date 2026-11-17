"""Illustrative product visuals (data/seeds/product_visuals.py) and their place in PIM approval. No services needed."""
import copy
import importlib.util
import json
import sys
from io import BytesIO

import pytest
from PIL import Image

from product_sync.pim import ROOT, approved, digest, to_document

spec = importlib.util.spec_from_file_location('product_visuals', ROOT / 'data/seeds/product_visuals.py')
visuals = importlib.util.module_from_spec(spec)
sys.modules['product_visuals'] = visuals
spec.loader.exec_module(visuals)

CATALOGUE = json.loads((ROOT / 'data/catalog/mongodb_products.json').read_text(encoding='utf-8'))


def pim_product(document, images=None):
    """A UnoPim REST product as product-sync reads it, approved for its content."""
    common = {'mh_' + key: str(document.get(key, '')) for key in
              ['product_id', 'name', 'description', 'brand', 'category', 'price_cents', 'currency',
               'source_version', 'source_revision', 'publication_version', 'published_at',
               'technical_validation_version']}
    common.update(mh_source_revision='1', mh_description='', mh_approval_status='APPROVED', mh_approved_hash='')
    for key, value in document['attributes'].items():
        common['mh_spec_' + key] = (json.dumps(value, sort_keys=True) if isinstance(value, (dict, list))
                                    else str(value).lower() if isinstance(value, bool) else str(value))
    product = {'sku': document['sku'], 'status': int(document['active']), 'values': {'common': common}}
    common['mh_approved_hash'] = digest(to_document(product))
    if images is not None:
        common[visuals.ATTRIBUTE] = images
    return product


@pytest.mark.parametrize('document', [next(p for p in CATALOGUE if p['category'] == c) for c in visuals.CATEGORIES],
                         ids=list(visuals.CATEGORIES))
def test_each_category_renders_a_square_webp_deterministically(document):
    first, second = visuals.render(document), visuals.render(document)
    assert first == second
    image = Image.open(BytesIO(first))
    assert image.format == 'WEBP' and image.size == (visuals.SIZE, visuals.SIZE)
    assert len(first) < 60_000


def test_key_specification_comes_from_the_approved_attributes():
    cpu = {'category': 'CPU', 'attributes': {'socket': 'AM5', 'tdp_w': 65, 'memory_type': 'DDR5'}}
    assert visuals.key_spec(cpu) == 'AM5 · 65 W · DDR5'
    ssd = {'category': 'SSD', 'attributes': {'capacity_gb': 2000, 'interface': 'NVMe'}}
    assert visuals.key_spec(ssd) == '2 To · NVMe'
    assert visuals.key_spec({'category': 'RAM', 'attributes': {'capacity_gb': 32, 'modules': 1}}) == '32 Go'


def test_missing_attributes_never_invent_a_specification():
    assert visuals.key_spec({'category': 'GPU', 'attributes': {}}) == ''
    assert visuals.key_spec({'category': 'UNKNOWN', 'attributes': {'x': 1}}) == ''


def test_a_linked_visual_does_not_change_the_approved_content():
    """Linking or replacing a visual in the DAM never alters what product-sync publishes (11b)."""
    document = CATALOGUE[0]
    plain = pim_product(document)
    linked = pim_product(document, images='42')
    replaced = copy.deepcopy(linked)
    replaced['values']['common'][visuals.ATTRIBUTE] = '43,44'
    assert approved(plain) == approved(linked) == approved(replaced)
    assert 'images' not in approved(linked) and visuals.ATTRIBUTE not in json.dumps(approved(linked))


def test_linked_ids_accepts_the_dam_value_formats():
    assert visuals.linked_ids({'values': {'common': {visuals.ATTRIBUTE: '7'}}}) == ['7']
    assert visuals.linked_ids({'values': {'common': {visuals.ATTRIBUTE: '7, 8'}}}) == ['7', '8']
    assert visuals.linked_ids({'values': {'common': {visuals.ATTRIBUTE: [7, 8]}}}) == ['7', '8']
    assert visuals.linked_ids({'values': {'common': {}}}) == []
    assert visuals.linked_ids({'values': {'common': {visuals.ATTRIBUTE: ''}}}) == []
