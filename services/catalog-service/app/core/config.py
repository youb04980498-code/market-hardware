"""Catalog settings and MongoDB clients. ROOT is the repository root (or /app in the image)."""
import os
from pathlib import Path

from dotenv import dotenv_values
from pymongo import MongoClient

SERVICE = 'catalog'
ROOT = Path(__file__).resolve().parents[4]


def settings():
    return {**dotenv_values(ROOT / '.env'), **os.environ}


def mongo(access='sync'):
    env = settings()
    prefix = 'MONGO_CATALOG_READ' if access == 'read' else 'MONGO_CATALOG_SYNC'
    return MongoClient(env.get('MONGO_HOST', '127.0.0.1'),
                       username=env[prefix + '_USER'], password=env[prefix + '_PASSWORD'],
                       authSource='market_catalog', tz_aware=True, serverSelectionTimeoutMS=10000)


def cache_redis_url():
    """Redis of the catalogue response cache (step 6b). The host default serves tools run outside Docker."""
    return settings().get('CATALOG_REDIS_URL', 'redis://127.0.0.1:6379/0')
