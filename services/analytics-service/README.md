# analytics

Runtime: `uvicorn analytics_service.main:app --host 0.0.0.0 --port 8080`. Actual implementation is under `services/analytics-service/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `analytics`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).

Database ownership: separate market_analytics database; market_analytics_api read-only role.
