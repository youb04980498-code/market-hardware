"""Validated-token memory and connection pool switch of market_common (step 6). No platform needed."""
import time

import pytest
from fastapi import HTTPException

from market_common import common

USER = {'user_id': 7, 'roles': ['customer']}


@pytest.fixture
def auth(monkeypatch):
    calls = []
    monkeypatch.setattr(common, 'VALIDATED', common.ValidatedTokens())
    monkeypatch.setattr(common, 'decode_access', lambda token: {'type': 'access', 'exp': time.time() + 600})

    def validate(caller, target, method, path, bearer=None):
        calls.append(bearer)
        if bearer == 'revoked':
            raise common.RemoteError(401, 'UNAUTHENTICATED')
        return {'user_id': 7, 'roles': ['customer']}
    monkeypatch.setattr(common, 'remote', validate)
    dependency = common.authenticated('orders')

    def call(token):
        return dependency(None, type('Credentials', (), {'credentials': token})())
    return call, calls


def test_a_validated_token_is_not_sent_to_auth_again(auth):
    call, calls = auth
    assert call('token-a') == USER
    assert call('token-a') == USER
    assert call('token-b') == USER
    assert calls == ['token-a', 'token-b']


def test_cached_user_cannot_be_altered_by_a_caller(auth):
    call, _ = auth
    call('token-a')['roles'].append('admin')
    assert call('token-a') == USER


def test_refused_tokens_are_never_remembered(auth):
    call, calls = auth
    for _ in range(2):
        with pytest.raises(HTTPException) as refused:
            call('revoked')
        assert refused.value.status_code == 401
    assert calls == ['revoked', 'revoked']


def test_memory_expires_and_can_be_disabled(auth, monkeypatch):
    call, calls = auth
    monkeypatch.setenv('AUTH_CACHE_SECONDS', '0')
    call('token-a')
    call('token-a')
    assert calls == ['token-a', 'token-a']
    monkeypatch.setenv('AUTH_CACHE_SECONDS', '0.05')
    call('token-b')
    time.sleep(0.1)
    call('token-b')
    assert calls.count('token-b') == 2


def test_memory_never_outlives_the_token(monkeypatch):
    cache = common.ValidatedTokens()
    cache.put('t', USER, expires_at=time.time() - 1)
    assert cache.get('t') is None


def test_capacity_is_bounded():
    cache = common.ValidatedTokens(capacity=2)
    for token in ['a', 'b', 'c']:
        cache.put(token, USER, expires_at=time.time() + 60)
    assert cache.get('a') is None and cache.get('c') == USER


def test_pool_can_be_disabled(monkeypatch):
    monkeypatch.setenv('PG_POOL', '0')
    assert common._pool('orders') is None
