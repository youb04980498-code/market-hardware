"""Product images: approved DAM assets copied to the public catalogue media bucket.

The storefront never reads UnoPim. At publication, product-sync downloads each
approved asset from the DAM, checks that its SHA-256 is the one bound to the
approval, and writes it under an immutable, content-addressed key in MinIO.
Traefik serves that bucket read-only under /media/.
"""
import hashlib
import struct
from io import BytesIO

BUCKET = 'catalog-media'
URL_PREFIX = '/media/'
CACHE_CONTROL = 'public, max-age=31536000, immutable'
MAX_BYTES = 5 * 1024 * 1024
EXTENSIONS = {'image/webp': 'webp', 'image/png': 'png', 'image/jpeg': 'jpg'}


class MediaError(RuntimeError):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def content_type(data):
    """Accept only raster images identified by their magic bytes (never by a client-supplied name)."""
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    raise MediaError('Unsupported image format')


def dimensions(data):
    """(width, height) for WebP and PNG; (None, None) when the header does not say."""
    kind = content_type(data)
    if kind == 'image/png' and len(data) >= 24:
        return struct.unpack('>II', data[16:24])
    if kind == 'image/webp' and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b'VP8 ':
            width, height = struct.unpack('<HH', data[26:30])
            return width & 0x3FFF, height & 0x3FFF
        if chunk == b'VP8L':
            bits = int.from_bytes(data[21:25], 'little')
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b'VP8X':
            return int.from_bytes(data[24:27], 'little') + 1, int.from_bytes(data[27:30], 'little') + 1
    return None, None


def object_key(sku, digest, kind):
    return f'products/{sku}/{digest[:16]}.{EXTENSIONS[kind]}'


class MediaStore:
    """Write-only access to the public media bucket (dedicated MinIO account, see scripts/configure-media.py)."""

    def __init__(self, client, bucket=BUCKET):
        self.client, self.bucket = client, bucket

    @classmethod
    def from_env(cls, env=None):
        """Compose sets the in-network endpoint; host tools default to the published local port."""
        if env is None:
            from catalog_service.core.config import settings
            env = settings()
        access, secret = env.get('CATALOG_MEDIA_ACCESS_KEY'), env.get('CATALOG_MEDIA_SECRET_KEY')
        if not access or not secret:
            return None
        from urllib.parse import urlparse

        from minio import Minio
        endpoint = urlparse(env.get('CATALOG_MEDIA_S3_ENDPOINT', 'http://127.0.0.1:9000'))
        # Explicit region: the write-only account may not call GetBucketLocation.
        return cls(Minio(endpoint.netloc, access_key=access, secret_key=secret, secure=endpoint.scheme == 'https',
                         region='us-east-1'))

    def put(self, key, data, kind):
        # Content-addressed keys are immutable: an existing object is already the right bytes.
        from minio.error import S3Error
        try:
            self.client.stat_object(self.bucket, key)
            return
        except S3Error as exc:
            if exc.code not in {'NoSuchKey', 'NoSuchObject', 'ResourceNotFound'}:
                raise
        self.client.put_object(self.bucket, key, BytesIO(data), len(data), content_type=kind,
                               metadata={'Cache-Control': CACHE_CONTROL})


def publish_images(document, download, store):
    """Copy the approved images of one product; return the image entries of its projection.

    `download(asset_id)` returns the DAM bytes. Raises MediaError if an asset no longer
    matches the SHA-256 bound to the approval: a replaced file needs a new approval."""
    images = document.get('images') or []
    if not images:
        return []
    if store is None:
        raise MediaError('Catalogue media store is not configured')
    published = []
    for image in images:
        data = download(image['asset_id'])
        if data is None:
            raise MediaError('Approved image is missing from the DAM')
        if len(data) > MAX_BYTES:
            raise MediaError('Image exceeds the publication size limit')
        if sha256(data) != image['sha256']:
            raise MediaError('Image content does not match its approval')
        kind = content_type(data)
        width, height = dimensions(data)
        key = object_key(document['sku'], image['sha256'], kind)
        store.put(key, data, kind)
        entry = {'asset_id': image['asset_id'], 'sha256': image['sha256'], 'url': URL_PREFIX + key,
                 'alt': f"{document['brand']} {document['name']}", 'content_type': kind}
        if width and height:
            entry.update(width=width, height=height)
        published.append(entry)
    return published
