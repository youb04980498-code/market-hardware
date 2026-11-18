"""Step 11c: approved DAM images published by product-sync (product_sync.media, image approval in pim). No services."""
import hashlib
from io import BytesIO

import pytest
from PIL import Image

from product_sync.media import (
    MAX_BYTES,
    MediaError,
    content_type,
    dimensions,
    object_key,
    publish_images,
)
from product_sync.pim import digest, image_entries, to_document


def encode(fmt, size=(640, 480), **options):
    buffer = BytesIO()
    Image.new('RGB', size, '#2a78d6').save(buffer, fmt, **options)
    return buffer.getvalue()


WEBP = encode('WEBP', quality=80)


class Store:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, kind):
        self.objects[key] = (data, kind)


def document(images):
    return {'sku': 'MH-CPU-1001', 'brand': 'AMD', 'name': 'Ryzen 7 7800X3D', 'images': images}


def approved_image(data, asset_id=7):
    return {'asset_id': asset_id, 'sha256': hashlib.sha256(data).hexdigest()}


@pytest.mark.parametrize('data,expected', [
    (WEBP, (640, 480)),
    (encode('WEBP', lossless=True), (640, 480)),
    (encode('PNG'), (640, 480)),
    (encode('JPEG'), (None, None)),
], ids=['webp-lossy', 'webp-lossless', 'png', 'jpeg'])
def test_dimensions_are_read_from_the_image_header(data, expected):
    assert dimensions(data) == expected


@pytest.mark.parametrize('data', [b'<svg xmlns="http://www.w3.org/2000/svg"/>', b'<html><script>x</script>',
                                  b'GIF89a....', b''], ids=['svg', 'html', 'gif', 'empty'])
def test_only_raster_images_identified_by_their_bytes_are_accepted(data):
    with pytest.raises(MediaError):
        content_type(data)


def test_an_approved_image_is_published_under_an_immutable_content_address():
    store = Store()
    image = approved_image(WEBP)
    [entry] = publish_images(document([image]), lambda asset: WEBP, store)
    key = object_key('MH-CPU-1001', image['sha256'], 'image/webp')
    assert key == f"products/MH-CPU-1001/{image['sha256'][:16]}.webp"
    assert store.objects == {key: (WEBP, 'image/webp')}
    assert entry == {'asset_id': 7, 'sha256': image['sha256'], 'url': '/media/' + key, 'alt': 'AMD Ryzen 7 7800X3D',
                     'content_type': 'image/webp', 'width': 640, 'height': 480}


def test_a_dam_file_replaced_after_approval_is_never_published():
    store = Store()
    replaced = encode('WEBP', size=(10, 10))
    with pytest.raises(MediaError, match='does not match its approval'):
        publish_images(document([approved_image(WEBP)]), lambda asset: replaced, store)
    assert store.objects == {}


def test_a_missing_or_oversized_asset_is_refused():
    with pytest.raises(MediaError, match='missing'):
        publish_images(document([approved_image(WEBP)]), lambda asset: None, Store())
    big = WEBP + b'\0' * MAX_BYTES
    with pytest.raises(MediaError, match='size limit'):
        publish_images(document([approved_image(big)]), lambda asset: big, Store())


def test_images_need_a_configured_media_store():
    with pytest.raises(MediaError, match='not configured'):
        publish_images(document([approved_image(WEBP)]), lambda asset: WEBP, None)
    assert publish_images(document([]), lambda asset: WEBP, None) == []


def product(common):
    base = {'mh_product_id': '1001', 'mh_name': 'Ryzen', 'mh_brand': 'AMD', 'mh_category': 'CPU',
            'mh_price_cents': '19900', 'mh_currency': 'EUR', 'mh_source_version': 'v1', 'mh_source_revision': '1',
            'mh_publication_version': '1', 'mh_published_at': '2026-11-18T08:00:00Z',
            'mh_technical_validation_version': 'rules-v3-1', 'mh_description': ''}
    return {'sku': 'MH-CPU-1001', 'status': 1, 'values': {'common': {**base, **common}}}


def test_only_an_approved_digest_puts_an_image_in_the_publication():
    sha = 'a' * 64
    plain = to_document(product({}))
    linked_only = to_document(product({'mh_images': '7'}))
    bound = to_document(product({'mh_images': '7', 'mh_image_sha256': sha}))
    assert 'images' not in plain and 'images' not in linked_only
    assert digest(linked_only) == digest(plain), 'a link alone must not change an existing approval'
    assert bound['images'] == [{'asset_id': 7, 'sha256': sha}]
    assert digest(bound) != digest(plain), 'the approved image is part of the approved content'


def test_digests_must_match_every_linked_asset():
    assert image_entries({'mh_images': '7,8', 'mh_image_sha256': 'a' * 64}) == []
    assert image_entries({'mh_images': [7, 8], 'mh_image_sha256': f"{'a' * 64},{'b' * 64}"}) == [
        {'asset_id': 7, 'sha256': 'a' * 64}, {'asset_id': 8, 'sha256': 'b' * 64}]
