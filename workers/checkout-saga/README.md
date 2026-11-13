# checkout-saga

Runtime: `python -m checkout_saga.main`. Actual implementation is under `workers/checkout-saga/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `checkout-saga`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).
