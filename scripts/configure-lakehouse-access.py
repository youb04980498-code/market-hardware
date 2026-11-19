"""Idempotent MinIO accounts for the lakehouse compute engines (step 12a). Secrets go to .env only.

For each engine of market_analytics.access.ENGINES: a policy `<engine>-policy` (read the bucket,
write only the Delta tables it owns) and an account `<engine>` whose generated secret is saved as
LAKEHOUSE_<ENGINE>_SECRET_KEY in .env. Run after scripts/configure-analytics.py (bucket created).
"""
import secrets
import sys
from pathlib import Path

from dotenv import dotenv_values, set_key
from minio.credentials import StaticProvider
from minio.error import MinioAdminException
from minio.minioadmin import MinioAdmin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'libs/market-analytics'))
from market_analytics.access import ENGINES, policy

ENDPOINT = '127.0.0.1:9000'


def secret_name(engine):
    return 'LAKEHOUSE_' + engine.removeprefix('lakehouse-').upper() + '_SECRET_KEY'


def main():
    path = ROOT / '.env'
    env = dotenv_values(path)
    bucket = env.get('ANALYTICS_BUCKET') or 'market-lakehouse'
    admin = MinioAdmin(endpoint=ENDPOINT, credentials=StaticProvider(env['MINIO_ROOT_USER'],
                                                                     env['MINIO_ROOT_PASSWORD']), secure=False)
    for engine, owned in ENGINES.items():
        name = engine + '-policy'
        admin.policy_add(name, policy=policy(bucket, owned))
        key = secret_name(engine)
        secret = env.get(key)
        try:
            admin.user_info(engine)
            exists = True
        except MinioAdminException:
            exists = False
        if exists and not secret:
            raise RuntimeError(f'MinIO account {engine} exists but {key} is not in .env; keep the original .env')
        if not secret:
            secret = secrets.token_urlsafe(32)
            set_key(str(path), key, secret)
        if not exists:
            admin.user_add(engine, secret)
        try:
            admin.attach_policy([name], user=engine)
        except MinioAdminException as exc:
            if 'already' not in str(exc).lower():
                raise
        print(f'{engine}: writes {len(owned)} table prefix(es) of {bucket}' if owned else f'{engine}: read only')
    print('Secrets saved in .env (never printed).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
