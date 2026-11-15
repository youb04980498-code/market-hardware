"""Redis availability cache: PostgreSQL stays the truth, Redis only answers faster, failures fall back."""
import pytest

from stock_service.core import cache


class FakePipeline:
    def __init__(self, redis):
        self.redis, self.calls = redis, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def set(self, key, value, ex=None, nx=False):
        self.calls.append((key, value, nx))

    def execute(self):
        if self.redis.broken:
            raise ConnectionError('down')
        for key, value, nx in self.calls:
            if not (nx and key in self.redis.data):
                self.redis.data[key] = str(value).encode()


class FakeRedis:
    def __init__(self):
        self.data, self.broken = {}, False

    def mget(self, keys):
        if self.broken:
            raise ConnectionError('down')
        return [self.data.get(k) for k in keys]

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    def delete(self, *keys):
        for k in keys:
            self.data.pop(k, None)


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(cache, '_state', {'client': fake, 'down_until': 0.0})
    monkeypatch.setattr(cache, 'env', lambda: {'REDIS_URL': 'redis://fake'})
    return fake


@pytest.fixture
def database(monkeypatch):
    """PostgreSQL stand-in: {(product, warehouse): available}; records which pairs were queried."""
    rows, queried = {}, []

    def available_rows(conn, pairs):
        queried.append(list(pairs))
        return [{'product_id': p, 'warehouse_id': w, 'available': rows[(p, w)]} for p, w in pairs if (p, w) in rows]
    monkeypatch.setattr(cache, 'available_rows', available_rows)
    return rows, queried


def test_hits_are_served_by_redis_without_postgres(redis, database):
    _rows, queried = database
    redis.data[cache.key(1, 101)] = b'7'
    assert cache.read(None, [(1, 101)]) == {(1, 101): 7}
    assert queried == []


def test_misses_are_read_from_postgres_and_backfilled(redis, database):
    rows, queried = database
    rows[(2, 101)] = 3
    assert cache.read(None, [(2, 101), (3, 101)]) == {(2, 101): 3, (3, 101): 0}  # no stock row = nothing to sell
    assert queried == [[(2, 101), (3, 101)]]
    assert redis.data[cache.key(2, 101)] == b'3'


def test_backfill_never_overwrites_a_newer_published_value(redis, database):
    """A reader that saw an old PostgreSQL value must not replace what a writer published meanwhile."""
    rows, _ = database
    rows[(4, 101)] = 5                       # value read by the reader
    original = redis.mget

    def racing_mget(keys):
        result = original(keys)
        redis.data[cache.key(4, 101)] = b'0'  # a writer sells the last units right after the miss
        return result
    redis.mget = racing_mget
    cache.read(None, [(4, 101)])
    assert redis.data[cache.key(4, 101)] == b'0'


def test_writers_publish_and_failed_commits_forget(redis, database):
    rows, _ = database
    rows[(5, 101)] = 0
    redis.data[cache.key(5, 101)] = b'1'
    cache.publish(None, [(5, 101)])
    assert redis.data[cache.key(5, 101)] == b'0'
    cache.forget([(5, 101)])
    assert cache.key(5, 101) not in redis.data


def test_redis_failure_falls_back_to_postgres_and_backs_off(redis, database):
    rows, _queried = database
    rows[(6, 101)] = 2
    redis.broken = True
    assert cache.read(None, [(6, 101)]) == {(6, 101): 2}
    assert cache._state['down_until'] > 0
    assert cache.client() is None            # no new attempt during the back-off window
    cache.publish(None, [(6, 101)])          # writers never fail because of the cache


def test_cache_disabled_without_url(monkeypatch, database):
    rows, queried = database
    rows[(7, 101)] = 4
    monkeypatch.setattr(cache, 'env', dict)
    monkeypatch.setattr(cache, '_state', {'client': None, 'down_until': 0.0})
    assert cache.read(None, [(7, 101)]) == {(7, 101): 4}
    assert queried == [[(7, 101)]]
