# analytics

- Entry: `uvicorn main:app --app-dir services/analytics --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_analytics.api`; ownership: materialized market_analytics database; API role; no source/S3 credentials.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
