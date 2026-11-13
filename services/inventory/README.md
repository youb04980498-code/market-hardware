# inventory

- Entry: `uvicorn main:app --app-dir services/inventory --host 0.0.0.0 --port 8080` (Compose owns runtime configuration).
- Implementation: `market_commerce.inventory`; ownership: market_db.inventory; market_inventory_api.
- [Runtime map and contracts](../../docs/ARCHITECTURE.md), [start/verify/recovery](../../docs/OPERATIONS.md), [first installation](../../docs/COLD_START.md).
