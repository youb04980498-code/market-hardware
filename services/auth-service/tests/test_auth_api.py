"""Auth request validation, refresh-cookie handling and the public contract, without a database."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from starlette.requests import Request

from auth_service.main import app
from auth_service.schemas.auth import Login, Register
from auth_service.security.cookies import refresh_value, set_refresh_cookie

CONTRACT = Path(__file__).resolve().parents[3] / 'contracts/openapi/auth.v1.json'
VALID = {'username': 'ada.l', 'email': 'ada@example.test', 'password': 'x' * 12, 'first_name': 'Ada', 'last_name': 'L'}


def request(cookies=''):
    return Request({'type': 'http', 'headers': [(b'cookie', cookies.encode())] if cookies else []})


def test_public_openapi_matches_versioned_contract_and_hides_internal_routes():
    document = app.openapi()
    assert document == json.loads(CONTRACT.read_text(encoding='utf-8'))
    assert not [path for path in document['paths'] if path.startswith('/internal/')]


@pytest.mark.parametrize('change', [{'password': 'short'}, {'username': 'no spaces'}, {'email': 'missing-at'}, {'role': 'admin'}])
def test_registration_rejects_weak_or_unexpected_input(change):
    with pytest.raises(ValidationError):
        Register(**(VALID | change))


def test_login_forbids_extra_fields():
    with pytest.raises(ValidationError):
        Login(username='ada', password='secret', remember=True)


def test_refresh_cookie_is_http_only_strict_and_scoped_to_auth():
    response = Response()
    set_refresh_cookie(response, 'token-value')
    cookies = response.headers.getlist('set-cookie')
    refresh = next(c for c in cookies if c.startswith('market_refresh='))
    marker = next(c for c in cookies if c.startswith('market_session='))
    assert 'HttpOnly' in refresh and 'SameSite=strict' in refresh and 'Path=/api/auth' in refresh
    assert 'HttpOnly' not in marker and 'token-value' not in marker


def test_refresh_requires_a_body_token_or_the_cookie():
    with pytest.raises(HTTPException) as error:
        refresh_value(None, request())
    assert error.value.status_code == 401
    assert refresh_value(None, request('market_refresh=from-cookie')) == 'from-cookie'
