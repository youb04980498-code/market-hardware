"""Idempotent MinIO provisioning for invoice PDFs (step 20). Secrets go to .env, never to the console.

- bucket `market-invoices`: private, no anonymous access at all (invoices are personal financial documents);
- MinIO account `invoice-store`: read and write under market-invoices/invoices/* only, shared by the invoice worker
  (writes) and the Payments API (reads after checking ownership). Its generated secret is saved as
  INVOICE_STORE_ACCESS_KEY / INVOICE_STORE_SECRET_KEY.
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
ENDPOINT = '127.0.0.1:9000'
BUCKET = 'market-invoices'
ACCOUNT = 'invoice-store'
POLICY = 'invoice-store-rw'
OBJECTS = f'arn:aws:s3:::{BUCKET}/invoices/*'
READ_WRITE = {'Version': '2012-10-17', 'Statement': [
    {'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:PutObject'], 'Resource': [OBJECTS]}]}


def main():
    path = ROOT / '.env'
    env = dotenv_values(path)
    root = StaticProvider(env['MINIO_ROOT_USER'], env['MINIO_ROOT_PASSWORD'])
    client = Minio(ENDPOINT, credentials=root, secure=False)
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
    client.delete_bucket_policy(BUCKET)  # private: no anonymous statement may survive a manual change

    admin = MinioAdmin(endpoint=ENDPOINT, credentials=root, secure=False)
    admin.policy_add(POLICY, policy=READ_WRITE)
    secret = env.get('INVOICE_STORE_SECRET_KEY')
    try:
        admin.user_info(ACCOUNT)
        exists = True
    except MinioAdminException:
        exists = False
    if exists and not secret:
        raise RuntimeError('MinIO account exists but its secret is not in .env; keep the original .env')
    if not secret:
        secret = secrets.token_urlsafe(32)
        set_key(str(path), 'INVOICE_STORE_SECRET_KEY', secret)
    set_key(str(path), 'INVOICE_STORE_ACCESS_KEY', ACCOUNT)
    if not exists:
        admin.user_add(ACCOUNT, secret)
    try:
        admin.attach_policy([POLICY], user=ACCOUNT)
    except MinioAdminException as exc:
        if 'already' not in str(exc).lower():
            raise
    print(json.dumps({'bucket': BUCKET, 'public_access': False, 'account': ACCOUNT,
                      'credentials': 'saved in .env'}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
