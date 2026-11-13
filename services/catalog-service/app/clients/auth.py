"""Session check against Auth for the staff-only operations endpoint."""
import httpx

from ..core.config import settings


def me(token):
    """Returns the Auth /me response; raises httpx.HTTPError when Auth is unreachable."""
    return httpx.get(settings().get('AUTH_URL', 'http://auth:8080') + '/api/auth/me',
        headers={'Authorization': 'Bearer ' + token}, timeout=5, trust_env=False)
