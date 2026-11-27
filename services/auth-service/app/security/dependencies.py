"""FastAPI dependencies: the current user (JWT plus a live session) and trusted service callers."""
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from market_common.common import BEARER, decode_access, internal

from ..core.database import transaction
from ..exceptions.errors import unauthenticated
from ..repositories import users
from ..services.accounts import public_user


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = BEARER):
    claims = decode_access(credentials.credentials if credentials else '')
    if claims['type'] != 'access':
        unauthenticated()
    with transaction() as conn:
        row = users.active_with_session(conn, claims['sub'], claims['sid'])
        if row is None:
            unauthenticated()
        return public_user(conn, row)


USER = Depends(current_user)
# 'ai' (step 22, ADR 0028): the PC builder API validates its callers' tokens like the other services.
TRUSTED = [Depends(internal('auth', ('orders', 'inventory', 'payments', 'ai')))]
