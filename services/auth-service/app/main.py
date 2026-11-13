"""Auth service entry point: `uvicorn auth_service.main:app`."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import auth

app = create_app(SERVICE)
app.include_router(auth.router)
