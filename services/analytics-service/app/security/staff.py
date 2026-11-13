"""Staff-only access: a valid access JWT plus a live session confirmed by Auth."""
import httpx
from fastapi import Depends, Request

from market_common.common import BEARER, decode_access, require_staff

from ..clients import auth
from ..exceptions.errors import fail


def staff(request: Request, credentials=BEARER):
    if not credentials:
        fail(401, 'UNAUTHENTICATED', 'Authentication required')
    claims = decode_access(credentials.credentials)
    if claims.get('type') != 'access':
        fail(401, 'UNAUTHENTICATED', 'Access token required')
    try:
        result = auth.me(credentials.credentials)
    except httpx.HTTPError:
        fail(503, 'AUTH_UNAVAILABLE', 'Authentication service unavailable')
    if result.status_code in (401, 403):
        fail(401, 'UNAUTHENTICATED', 'Session expired or revoked')
    if result.status_code != 200:
        fail(503, 'AUTH_UNAVAILABLE', 'Authentication service unavailable')
    return require_staff(result.json())


STAFF = Depends(staff)
