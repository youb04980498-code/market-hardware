"""Staff-only access to catalogue operations: a live Auth session with the staff or admin role."""
import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer

from ..clients import auth

bearer = HTTPBearer(auto_error=False)
BEARER = Depends(bearer)


def staff(credentials=BEARER):
    if credentials is None:
        raise HTTPException(401, 'Authentication required')
    try:
        response = auth.me(credentials.credentials)
    except httpx.HTTPError:
        raise HTTPException(503, 'Authentication service unavailable') from None
    if response.status_code in (401, 403):
        raise HTTPException(401, 'Active session required')
    if response.status_code != 200:
        raise HTTPException(503, 'Authentication service unavailable')
    user = response.json()
    if not set(user.get('roles', [])) & {'admin', 'staff'}:
        raise HTTPException(403, 'Staff access required')
    return user


STAFF = Depends(staff)
