# inventory

Runtime: `uvicorn stock_service.main:app --host 0.0.0.0 --port 8080`. Actual implementation is under `services/stock-service/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `inventory`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).

Database ownership: inventory schema; market_inventory_api.
