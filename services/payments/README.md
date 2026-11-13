# payments

- Entry: `uvicorn main:app --app-dir services/payments --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_commerce.payments`; ownership: market_db.payments; market_payments_api.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
