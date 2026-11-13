# product-sync

Runtime: `python -m product_sync.main`. Actual implementation is under `workers/product-sync/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `product-sync`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).
