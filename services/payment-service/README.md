# payments

Runtime: `uvicorn payment_service.main:app --host 0.0.0.0 --port 8080`. Actual implementation is under `services/payment-service/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `payments`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).

Database ownership: payments schema; market_payments_api.
