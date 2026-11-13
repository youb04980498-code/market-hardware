# auth

- Entry: `uvicorn main:app --app-dir services/auth --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_commerce.auth`; ownership: market_db.auth; market_auth_api.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
