# log-retention

Runtime: `python -m log_retention.main`. Actual implementation is under `workers/log-retention/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `log-retention`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).
