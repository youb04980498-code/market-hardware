"""Refresh tokens travel in a scoped HttpOnly SameSite cookie that frontend JavaScript never reads."""
from ..core.config import REFRESH_COOKIE, REFRESH_SECONDS, SESSION_COOKIE, cookie_secure
from ..exceptions.errors import unauthenticated


def set_refresh_cookie(response, token):
    response.set_cookie(REFRESH_COOKIE, token, max_age=REFRESH_SECONDS,
        httponly=True, secure=cookie_secure(), samesite='strict', path='/api/auth')
    # This non-secret marker lets the SPA skip an expected 401 on anonymous startup.
    response.set_cookie(SESSION_COOKIE, '1', max_age=REFRESH_SECONDS,
        httponly=False, secure=cookie_secure(), samesite='strict', path='/')


def clear_refresh_cookie(response):
    response.delete_cookie(REFRESH_COOKIE, httponly=True, secure=cookie_secure(),
        samesite='strict', path='/api/auth')
    response.delete_cookie(SESSION_COOKIE, httponly=False, secure=cookie_secure(),
        samesite='strict', path='/')


def supplied_refresh(body, request):
    return body.refresh_token if body and body.refresh_token else request.cookies.get(REFRESH_COOKIE)


def refresh_value(body, request):
    value = supplied_refresh(body, request)
    if not value:
        unauthenticated()
    return value
