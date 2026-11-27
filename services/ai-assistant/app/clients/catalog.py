"""Published catalogue read through Catalog GraphQL (prices and approved attributes; MongoDB is never read)."""
import threading
import time
from datetime import UTC, datetime

import httpx

from ..core.config import settings
from ..services.solver import CATEGORIES, Part

QUERY = '''query($category:Category!,$page:Int!){products(category:$category,page:$page,pageSize:100){
  items{productId sku name brand category priceCents publicationVersion attributes} hasNext}}'''
_CACHE, _LOCK = {}, threading.Lock()


class CatalogUnavailable(RuntimeError):
    pass


def _fetch():
    url, parts = settings()['catalog_graphql_url'], []
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            for category in CATEGORIES:
                page = 1
                while True:
                    body = client.post(url, json={'query': QUERY, 'variables': {'category': category, 'page': page}}).json()
                    if body.get('errors') or not body.get('data'):
                        raise CatalogUnavailable('CATALOG_QUERY_FAILED')
                    result = body['data']['products']
                    parts += [Part(int(p['productId']), p['category'], p['name'], p['brand'], p['sku'],
                                   int(p['priceCents']), int(p['publicationVersion']), p['attributes'] or {})
                              for p in result['items']]
                    if not result['hasNext']:
                        break
                    page += 1
    except (httpx.HTTPError, ValueError):
        raise CatalogUnavailable('CATALOG_UNAVAILABLE') from None
    return parts


def published_parts():
    """(parts, checked_at): the whole published catalogue of the 8 PC categories, cached a few seconds."""
    ttl = settings()['catalog_cache_seconds']
    with _LOCK:
        cached = _CACHE.get('parts')
        if cached and time.monotonic() - cached[2] < ttl:
            return cached[0], cached[1]
        parts, checked_at = _fetch(), datetime.now(UTC)
        _CACHE['parts'] = (parts, checked_at, time.monotonic())
        return parts, checked_at
