"""FastAPI dependencies: authenticated users (validated by Auth), like the other APIs."""
from fastapi import Depends

from market_common.common import authenticated

from ..core.config import SERVICE

__all__ = ['USER']

USER = Depends(authenticated(SERVICE))
