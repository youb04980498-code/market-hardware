"""Public /api/auth endpoints and the internal session validation used by the other services."""
from fastapi import APIRouter, Request, Response

from ..schemas.auth import Login, Refresh, Register
from ..security.cookies import (
    clear_refresh_cookie,
    refresh_value,
    set_refresh_cookie,
    supplied_refresh,
)
from ..security.dependencies import TRUSTED, USER
from ..services import accounts

router = APIRouter()


@router.post('/api/auth/register', status_code=201)
def register(body: Register, request: Request):
    accounts.rate_limit(request, 'register')
    return accounts.register(body)


@router.post('/api/auth/login')
def login(body: Login, request: Request, response: Response):
    accounts.rate_limit(request, 'login')
    result = accounts.login(body)
    set_refresh_cookie(response, result['refresh_token'])
    return result


@router.post('/api/auth/refresh')
def refresh(request: Request, response: Response, body: Refresh | None = None):
    accounts.rate_limit(request, 'refresh')
    result = accounts.rotate(refresh_value(body, request))
    set_refresh_cookie(response, result['refresh_token'])
    return result


@router.post('/api/auth/logout')
def logout(request: Request, response: Response, body: Refresh | None = None):
    accounts.rate_limit(request, 'logout')
    accounts.logout(supplied_refresh(body, request))
    clear_refresh_cookie(response)
    return {'status': 'revoked'}


@router.get('/api/auth/me')
def me(user=USER):
    return user


@router.get('/internal/validate', dependencies=TRUSTED)
def validate(user=USER):
    return user
