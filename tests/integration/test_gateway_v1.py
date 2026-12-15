"""The brief asks for a version in API addresses: /api/v1/<service>/... answers like /api/<service>/..."""
import httpx
import pytest

BASE = 'http://127.0.0.1:8080'


@pytest.mark.parametrize('service', ['auth', 'orders', 'inventory', 'payments', 'analytics', 'ai'])
def test_versioned_address_reaches_the_same_service(service):
    plain = httpx.get(f'{BASE}/api/{service}/health', timeout=30, trust_env=False)
    versioned = httpx.get(f'{BASE}/api/v1/{service}/health', timeout=30, trust_env=False)
    assert versioned.status_code == plain.status_code == 200
    assert versioned.json() == plain.json()


def test_versioned_address_still_requires_authentication():
    assert httpx.get(f'{BASE}/api/v1/orders', timeout=30, trust_env=False).status_code == 401
