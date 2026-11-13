"""Payment service entry point: `uvicorn payment_service.main:app` (Compose service `payments`)."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import internal, payments

app = create_app(SERVICE)
app.include_router(payments.router)
app.include_router(internal.router)
