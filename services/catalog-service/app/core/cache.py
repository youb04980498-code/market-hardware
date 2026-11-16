"""Response cache of the public GraphQL catalogue (step 6b, ADR 0015).

The storefront's catalogue reads are anonymous and identical for everyone, and the catalogue only changes
when product-sync publishes. Successful anonymous responses are kept in Redis under
`catalog:gql:<generation>:<sha256 of the request body>` for CATALOG_CACHE_SECONDS (default 60, 0 disables).
product-sync increments `catalog:generation` around every publication, so the next read misses and is computed
from MongoDB/Neo4j again; the expiry bounds staleness if an increment is ever lost. MongoDB and Neo4j remain the
source of truth: a Redis outage only disables the cache for a while, it never fails a read.
"""
import hashlib
import logging
import time

from .config import cache_redis_url, settings

LOG = logging.getLogger('catalog-cache')
GENERATION = 'catalog:generation'
MAX_BODY = 65536
_state = {'client': None, 'url': None, 'down_until': 0.0}


def seconds() -> int:
    return max(0, int(settings().get('CATALOG_CACHE_SECONDS', '60')))


def client():
    url = cache_redis_url()
    if not url or seconds() == 0 or time.monotonic() < _state['down_until']:
        return None
    if _state['client'] is None or _state['url'] != url:
        import redis.asyncio as redis
        _state.update(client=redis.Redis.from_url(url, socket_timeout=1.0, socket_connect_timeout=0.5), url=url)
    return _state['client']


def unavailable(exc):
    LOG.warning('Catalogue cache unavailable (%s): reads go to MongoDB/Neo4j for 30 s', type(exc).__name__)
    _state['down_until'] = time.monotonic() + 30


def cacheable(request, body: bytes) -> bool:
    return (request.method == 'POST' and request.url.path.rstrip('/') == '/graphql'
            and 'authorization' not in request.headers and 0 < len(body) <= MAX_BODY)


async def key(redis, body: bytes) -> str:
    generation = int(await redis.get(GENERATION) or 0)
    return f'catalog:gql:{generation}:{hashlib.sha256(body).hexdigest()}'


def middleware(app):
    """Registers the cache in front of the GraphQL router (after instrumentation, so hits are still measured)."""
    from fastapi import Request
    from starlette.requests import ClientDisconnect
    from starlette.responses import Response

    @app.middleware('http')
    async def cached_catalogue(request: Request, call_next):
        redis = client()
        if redis is None:
            return await call_next(request)
        try:
            body = await request.body()
        except ClientDisconnect:
            return Response(status_code=499)  # the caller gave up: nothing to compute or to cache
        if not cacheable(request, body):
            return await call_next(request)
        try:
            name = await key(redis, body)
            hit = await redis.get(name)
        except TimeoutError:
            # A busy event loop also looks like a slow Redis: skip the cache for this read only. Switching it off
            # for 30 s here sent every read to MongoDB exactly when the process was overloaded (measured).
            return await call_next(request)
        except Exception as exc:  # noqa: BLE001 -- the cache must never fail a catalogue read
            unavailable(exc)
            return await call_next(request)
        if hit is not None:
            return Response(hit, media_type='application/json', headers={'X-Catalog-Cache': 'hit'})
        response = await call_next(request)
        if response.status_code != 200:
            return response
        content = b''.join([chunk async for chunk in response.body_iterator])
        headers = {k: v for k, v in response.headers.items() if k.lower() != 'content-length'}
        if b'"errors"' not in content:
            try:
                await redis.set(name, content, ex=seconds())
            except TimeoutError:
                pass
            except Exception as exc:  # noqa: BLE001
                unavailable(exc)
        return Response(content, status_code=200, headers={**headers, 'X-Catalog-Cache': 'miss'},
                        media_type=response.media_type)
