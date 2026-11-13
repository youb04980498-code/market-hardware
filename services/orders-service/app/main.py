"""Orders service entry point: `uvicorn orders_service.main:app`."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import internal, orders, promotions

app = create_app(SERVICE)
# Before orders.router: /api/orders/promo-codes must not be captured by /api/orders/{order_id}.
app.include_router(promotions.router)
app.include_router(orders.router)
app.include_router(internal.router)
