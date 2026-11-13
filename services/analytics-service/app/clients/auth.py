"""Session check against Auth. Analytics trusts only a live session, not the JWT signature alone."""
import httpx

from ..core.config import auth_url


def me(token):
    """Returns the Auth /me response; raises httpx.HTTPError when Auth is unreachable."""
    return httpx.get(auth_url() + '/api/auth/me',
        headers={'Authorization': 'Bearer ' + token}, timeout=5, trust_env=False)
