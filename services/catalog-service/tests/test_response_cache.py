"""Catalogue response cache (step 6b): anonymous successes only, generation invalidation, Redis outage tolerated."""
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from catalog_service.core import cache


class FakeRedis:
    def __init__(self, broken=False):
        self.data, self.broken = {}, broken

    async def get(self, key):
        if self.broken:
            raise ConnectionError('down')
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value

    def incr(self, key):
        self.data[key] = int(self.data.get(key, 0)) + 1


@pytest.fixture
def catalogue(monkeypatch):
    calls = []
    redis = FakeRedis()
    monkeypatch.setattr(cache, 'client', lambda: redis)
    monkeypatch.setattr(cache, '_state', {'client': None, 'url': None, 'down_until': 0.0})
    app = FastAPI()
    cache.middleware(app)

    @app.post('/graphql')
    async def graphql(request: Request):
        body = await request.json()
        calls.append(body)
        if body.get('query') == 'broken':
            return {'data': None, 'errors': [{'message': 'nope'}]}
        return {'data': {'products': len(calls)}}

    return TestClient(app), calls, redis


def test_identical_anonymous_reads_are_computed_once(catalogue):
    client, calls, _ = catalogue
    first = client.post('/graphql', json={'query': '{products}'})
    second = client.post('/graphql', json={'query': '{products}'})
    assert first.json() == second.json() == {'data': {'products': 1}}
    assert (first.headers['X-Catalog-Cache'], second.headers['X-Catalog-Cache']) == ('miss', 'hit')
    client.post('/graphql', json={'query': '{products}', 'variables': {'page': 2}})
    assert len(calls) == 2  # a different request body is a different key


def test_authenticated_reads_and_errors_are_never_cached(catalogue):
    client, calls, _ = catalogue
    for _ in range(2):
        client.post('/graphql', json={'query': '{products}'}, headers={'Authorization': 'Bearer x'})
        client.post('/graphql', json={'query': 'broken'})
    assert len(calls) == 4


def test_a_publication_invalidates_every_cached_read(catalogue):
    client, _, redis = catalogue
    client.post('/graphql', json={'query': '{products}'})
    redis.incr(cache.GENERATION)  # what product-sync does around each publication
    assert client.post('/graphql', json={'query': '{products}'}).json() == {'data': {'products': 2}}


def test_redis_outage_falls_back_to_the_catalogue(catalogue):
    client, calls, redis = catalogue
    redis.broken = True
    assert client.post('/graphql', json={'query': '{products}'}).status_code == 200
    assert cache._state['down_until'] > 0
    assert len(calls) == 1


def test_a_slow_answer_skips_the_cache_once_without_switching_it_off(catalogue, monkeypatch):
    client, calls, redis = catalogue

    async def slow(key):
        raise TimeoutError
    monkeypatch.setattr(redis, 'get', slow)
    assert client.post('/graphql', json={'query': '{products}'}).status_code == 200
    assert cache._state['down_until'] == 0.0 and len(calls) == 1
