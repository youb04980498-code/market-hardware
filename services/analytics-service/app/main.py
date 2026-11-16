"""Analytics service entry point: `uvicorn analytics_service.main:app`."""
from market_common.common import create_app

from .core import metrics
from .core.config import SERVICE
from .routers import analytics, clickstream, operations

app = create_app(SERVICE)
# Reuse public error/correlation conventions, but use the isolated serving connection for readiness.
app.router.routes = [r for r in app.router.routes if getattr(r, 'path', '') not in ('/health', '/api/analytics/health')]
app.include_router(analytics.router)
app.include_router(operations.router)
app.include_router(clickstream.router)
metrics.register()
