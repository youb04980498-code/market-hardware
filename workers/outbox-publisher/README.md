# outbox-publisher

Runtime: `python -m outbox_publisher.main`. Actual implementation is under `workers/outbox-publisher/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `outbox-publisher`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).
