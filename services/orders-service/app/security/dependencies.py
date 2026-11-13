"""FastAPI dependencies: authenticated users (validated by Auth) and trusted service callers."""
from fastapi import Depends

from market_common.common import authenticated, internal, require_staff, roles

from ..core.config import SERVICE

__all__ = ['USER', 'require_staff', 'roles', 'trusted']

USER = Depends(authenticated(SERVICE))


def trusted(*callers):
    return [Depends(internal(SERVICE, callers))]
