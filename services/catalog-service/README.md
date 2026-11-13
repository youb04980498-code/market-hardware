# catalog-graphql

Runtime: `uvicorn market_catalog.api:app --host 0.0.0.0 --port 8080`. Actual implementation is under `services/catalog-service/`; the Dockerfile builds this service independently using its pinned dependencies and shared libraries.

Compose identity `catalog-graphql`, API routes, role grants and persistent storage are retained. See [architecture](../../docs/ARCHITECTURE.md) and [operations](../../docs/OPERATIONS.md).

Database ownership: MongoDB/Neo4j catalogue reader credentials; no commerce schema access.
