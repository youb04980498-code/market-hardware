# orders

- Entry: `uvicorn main:app --app-dir services/orders --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_commerce.orders`; ownership: market_db.orders; market_orders_api.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
