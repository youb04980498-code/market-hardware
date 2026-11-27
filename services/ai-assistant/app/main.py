"""AI assistant service entry point: `uvicorn ai_service.main:app` (Compose service `ai-assistant`)."""
from market_common.common import create_app

from .core.config import SERVICE
from .routers import builds

app = create_app(SERVICE)
# No database of its own: replace the shared PostgreSQL readiness check by Auth + Neo4j (read-only) checks.
app.router.routes = [r for r in app.router.routes if getattr(r, 'path', '') not in ('/health', '/api/ai/health')]
app.include_router(builds.router)
