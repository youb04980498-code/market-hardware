"""Marketing photo drop (data/seeds/product_photos.py): file name -> product, pivot -> shared DAM asset."""
import hashlib
import json
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'data/seeds'))
import product_photos
from product_photos import (
    candidate,
    commons_candidate,
    model_token,
    normalise,
    parse_name,
    read_pivot,
)

from product_sync.pim import ROOT, approved, image_entries


def jpeg(size=(1600, 900), color='#2a78d6'):
    buffer = BytesIO()
    Image.new('RGB', size, color).save(buffer, 'JPEG')
    return buffer.getvalue()


CPUS = [d for d in json.loads((ROOT / 'data/catalog/mongodb_products.json').read_text(encoding='utf-8'))
        if d['category'] == 'CPU'][:3]
SOURCE, OTHER, TARGET = (d['sku'] for d in CPUS)


def product(document):
    """A valid UnoPim REST product (same shape as tests/unit/test_product_visuals.py)."""
    common = {'mh_' + key: str(document.get(key, '')) for key in
              ['product_id', 'name', 'brand', 'category', 'price_cents', 'currency', 'source_version',
               'publication_version', 'published_at', 'technical_validation_version']}
    common.update(mh_source_revision='1', mh_description='')
    for key, value in document['attributes'].items():
        common['mh_spec_' + key] = (json.dumps(value, sort_keys=True) if isinstance(value, (dict, list))
                                    else str(value).lower() if isinstance(value, bool) else str(value))
    return {'sku': document['sku'], 'status': int(document['active']), 'values': {'common': common}}

class FakePim:
    """The UnoPim REST surface used by ingest: directories, asset upload, tags, products, patch."""

    def __init__(self, products):
        self.items = {p['sku']: p for p in products}
        self.assets, self.directories, self.tagged = {}, [{'id': 1, 'name': 'Root', 'parent_id': None}], []

    def ensure(self, *args):
        return None

    def products(self):
        return list(self.items.values())

    def request(self, method, path, json=None, data=None, files=None, params=None):
        if method == 'GET' and path == 'directories':
            return {'data': self.directories}
        if method == 'GET' and path.startswith('directories/'):
            parent = int(path.split('/')[1])
            return {'data': {'children': [d for d in self.directories if d['parent_id'] == parent]}}
        if method == 'POST' and path == 'directories':
            node = {'id': len(self.directories) + 1, **json}
            self.directories.append(node)
            return {'data': node}
        if method == 'POST' and path == 'assets':
            created = []
            for _, (name, content, _) in files:
                asset_id = len(self.assets) + 1
                self.assets[asset_id] = content
                created.append({'id': asset_id, 'file_name': name})
            return {'files': created}
        if method == 'POST' and path == 'tags/bulk':
            self.tagged.extend(json['asset_ids'])
            return {}
        if method == 'GET' and path.startswith('families/'):
            return None
        raise AssertionError(f'unexpected {method} {path}')

    def download(self, asset_id):
        return self.assets.get(int(asset_id))

    def patch(self, sku, values):
        self.items[sku]['values']['common'].update(values)

    def close(self):
        pass


@pytest.fixture
def pim(monkeypatch):
    fake = FakePim([product(d) for d in CPUS])
    monkeypatch.setattr('product_sync.pim.UnoPim', lambda: fake)
    return fake


def test_the_file_name_identifies_the_product_and_view():
    assert parse_name(Path('mh-cpu-1001.jpg')) == ('MH-CPU-1001', 1)
    assert parse_name(Path('MH-CPU-1001_2.png')) == ('MH-CPU-1001', 2)
    assert parse_name(Path('photo finale (1).jpg')) == (None, None)


def test_photos_are_normalised_to_bounded_webp():
    data = normalise(jpeg())
    with Image.open(BytesIO(data)) as image:
        assert image.format == 'WEBP' and max(image.size) == 1200


def test_pivot_accepts_semicolon_or_comma(tmp_path):
    (tmp_path / 'a.csv').write_text('sku;image\nmhv-cpu-2001;MH-CPU-1001\n', encoding='utf-8')
    (tmp_path / 'b.csv').write_text('sku,image\nMHV-CPU-2001,photo.jpg\n,ignored\n', encoding='utf-8')
    assert read_pivot(tmp_path / 'a.csv') == [('MHV-CPU-2001', 'MH-CPU-1001')]
    assert read_pivot(tmp_path / 'b.csv') == [('MHV-CPU-2001', 'photo.jpg')]


def test_library_candidates_keep_only_usable_photographs():
    result = {'id': 'a1', 'title': 'AMD Ryzen 7600', 'width': 2000, 'height': 1500, 'filetype': 'jpg',
              'url': 'https://live.staticflickr.com/x.jpg', 'thumbnail': 'https://api/thumb', 'creator': 'Jane',
              'license': 'by', 'license_version': '2.0', 'foreign_landing_url': 'https://flickr/x'}
    assert candidate(result)['license'] == 'CC BY 2.0'
    assert candidate({**result, 'title': 'Ryzen block diagram'}) is None
    assert candidate({**result, 'title': 'graphics card fail'}) is None
    assert candidate({**result, 'width': 300}) is None
    assert candidate({**result, 'width': 4000, 'height': 500}) is None, 'banner-shaped'
    assert candidate({**result, 'filetype': 'gif'}) is None
    assert model_token('Ryzen 7 7800X3D') == '7800X3D'


def test_wikimedia_candidates_follow_the_same_rules():
    page = {'pageid': 9, 'title': 'File:DDR4 Corsair kit.jpg', 'imageinfo': [{'mime': 'image/jpeg', 'width': 3000,
            'height': 2000, 'thumburl': 'https://upload/t.jpg', 'descriptionurl': 'https://commons/f',
            'extmetadata': {'Artist': {'value': '<a href=x>Jane</a>'}, 'LicenseShortName': {'value': 'CC BY-SA 4.0'}}}]}
    photo = commons_candidate(page)
    assert photo['id'] == 'commons:9' and photo['author'] == 'Jane' and photo['title'] == 'DDR4 Corsair kit'
    assert commons_candidate({**page, 'title': 'File:DDR4 block diagram.png'}) is None
    svg = {**page, 'imageinfo': [{**page['imageinfo'][0], 'mime': 'image/svg+xml'}]}
    assert commons_candidate(svg) is None


def test_a_dropped_photo_is_filed_linked_and_approved_and_the_pivot_shares_it(pim, tmp_path):
    (tmp_path / (SOURCE.lower() + '.jpg')).write_bytes(jpeg())
    (tmp_path / 'redirections.csv').write_text(f'sku;image\n{TARGET};{SOURCE}\n', encoding='utf-8')
    assert product_photos.ingest_once(tmp_path) == 2
    source, target = pim.items[SOURCE], pim.items[TARGET]
    [entry] = image_entries(source['values']['common'])
    assert entry['sha256'] == hashlib.sha256(pim.assets[entry['asset_id']]).hexdigest()
    assert image_entries(target['values']['common']) == [entry], 'shared, not uploaded twice'
    assert len(pim.assets) == 1 and pim.tagged == [entry['asset_id']]
    assert approved(source) and approved(target)
    assert source['values']['common']['mh_publication_version'] == '2'
    assert not list(tmp_path.glob('*.jpg')) and len(list((tmp_path / 'traites').rglob('*'))) == 3
    assert product_photos.ingest_once(tmp_path) == 0, 'an empty drop does nothing'


def test_unknown_references_and_unreadable_files_are_refused_without_touching_products(pim, tmp_path):
    (tmp_path / 'MH-GPU-9999.jpg').write_bytes(jpeg())
    (tmp_path / f'{OTHER}.jpg').write_bytes(b'not an image')
    (tmp_path / 'redirections.csv').write_text(f'sku;image\n{TARGET};{OTHER}\n', encoding='utf-8')
    before = {sku: dict(p['values']['common']) for sku, p in pim.items.items()}
    assert product_photos.ingest_once(tmp_path) == 0
    assert {sku: p['values']['common'] for sku, p in pim.items.items()} == before
    assert pim.assets == {}
    rejected = tmp_path / 'rejets'
    assert 'référence inconnue' in (rejected / 'MH-GPU-9999.jpg.erreur.txt').read_text(encoding='utf-8')
    assert 'image illisible' in (rejected / f'{OTHER}.jpg.erreur.txt').read_text(encoding='utf-8')
