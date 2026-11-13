# catalog-graphql

- Entry: `uvicorn main:app --app-dir services/catalog-graphql --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_catalog.api`; ownership: MongoDB/Neo4j catalogue reader roles; no commerce schema.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
