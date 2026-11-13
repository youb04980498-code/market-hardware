"""Orders service entry point: `uvicorn orders_service.main:app`."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import internal, orders

app = create_app(SERVICE)
app.include_router(orders.router)
app.include_router(internal.router)
