"""Idempotent MinIO provisioning for catalogue images (step 11). Secrets go to .env, never to the console.

- bucket `catalog-media`: anonymous read of single objects under products/ only (no listing, no write);
- MinIO account `catalog-media-writer` for product-sync: read and write under catalog-media/products/ only,
  its generated secret saved as CATALOG_MEDIA_ACCESS_KEY / CATALOG_MEDIA_SECRET_KEY.
Traefik serves the bucket under /media/ (gateway/traefik/catalog.yml).
"""
import json
import secrets
import sys
from pathlib import Path

from dotenv import dotenv_values, set_key
from minio import Minio
from minio.credentials import StaticProvider
from minio.error import MinioAdminException
from minio.minioadmin import MinioAdmin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'workers/product-sync'))
from product_sync.media import BUCKET

ENDPOINT = '127.0.0.1:9000'
WRITER = 'catalog-media-writer'
POLICY = 'catalog-media-write'
OBJECTS = f'arn:aws:s3:::{BUCKET}/products/*'

PUBLIC_READ = {'Version': '2012-10-17', 'Statement': [
    {'Effect': 'Allow', 'Principal': {'AWS': ['*']}, 'Action': ['s3:GetObject'], 'Resource': [OBJECTS]}]}
WRITE = {'Version': '2012-10-17', 'Statement': [
    {'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:PutObject'], 'Resource': [OBJECTS]}]}


def main():
    path = ROOT / '.env'
    env = dotenv_values(path)
    root = StaticProvider(env['MINIO_ROOT_USER'], env['MINIO_ROOT_PASSWORD'])
    client = Minio(ENDPOINT, credentials=root, secure=False)
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
    client.set_bucket_policy(BUCKET, json.dumps(PUBLIC_READ))

    admin = MinioAdmin(endpoint=ENDPOINT, credentials=root, secure=False)
    admin.policy_add(POLICY, policy=WRITE)
    secret = env.get('CATALOG_MEDIA_SECRET_KEY')
    try:
        admin.user_info(WRITER)
        exists = True
    except MinioAdminException:
        exists = False
    if exists and not secret:
        raise RuntimeError('MinIO account exists but its secret is not in .env; keep the original .env')
    if not secret:
        secret = secrets.token_urlsafe(32)
        set_key(str(path), 'CATALOG_MEDIA_SECRET_KEY', secret)
    set_key(str(path), 'CATALOG_MEDIA_ACCESS_KEY', WRITER)
    if not exists:
        admin.user_add(WRITER, secret)
    try:
        admin.attach_policy([POLICY], user=WRITER)
    except MinioAdminException as exc:
        if 'already' not in str(exc).lower():
            raise
    print(f'Bucket {BUCKET} (public read of products/ only) and write-only account {WRITER} ready; '
          'credentials saved in .env.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
