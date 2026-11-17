"""FastAPI dependencies: authenticated users (validated by Auth) and trusted service callers."""
from fastapi import Depends

from market_common.common import authenticated, internal, require_staff

from ..core.config import SERVICE

__all__ = ['RETURNS', 'TRUSTED', 'USER', 'require_staff']

USER = Depends(authenticated(SERVICE))
TRUSTED = [Depends(internal(SERVICE))]
# Step 9 (ADR 0018): the stock service refunds received product returns (lookup and refund only).
RETURNS = [Depends(internal(SERVICE, ('orders', 'inventory')))]
