"""FastAPI dependencies: authenticated users (validated by Auth) and trusted service callers."""
from fastapi import Depends

from market_common.common import authenticated, internal, require_staff

from ..core.config import SERVICE

__all__ = ['BUILDER', 'TRUSTED', 'USER', 'require_staff']

USER = Depends(authenticated(SERVICE))
TRUSTED = [Depends(internal(SERVICE))]
# Step 22 (ADR 0028): the PC builder reads operational stock (read only, never reserves).
BUILDER = [Depends(internal(SERVICE, ('ai',)))]
