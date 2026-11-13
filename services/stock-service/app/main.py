"""Stock service entry point: `uvicorn stock_service.main:app` (Compose service `inventory`)."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import internal, stock

app = create_app(SERVICE)
app.include_router(internal.router)
app.include_router(stock.router)
