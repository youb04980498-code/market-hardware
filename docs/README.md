# Documentation map

Start with the [root README](../README.md). Use [COLD_START.md](COLD_START.md) for installation, the [V3 specification](MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) for requirements, and [ADRs](ADR/) for design decisions. API contracts in `data/contracts/` are checked against executable apps by `scripts/check-contracts.py`.

Phase reports are dated implementation evidence, not current uptime or fresh-install guarantees. Re-run the documented verification commands for current results. A line count is not a maintenance target: avoid repeating setup instructions in reports and prefer links to the canonical guide.

## Reserved folders

These empty V3 scaffolds are **not implemented in these directories**; implemented runtime locations are mapped in the root README. Their `.gitkeep` files intentionally preserve the scaffold.

- `data/contracts/graphql/`
- `database/seed/`
- `eventing/click-generator/`
- `frontend/src/features/catalog/`
- `frontend/src/features/logistics/`
- `frontend/src/features/observability/`
- `frontend/src/features/orders/`
- `frontend/src/features/overview/`
- `pipelines/quality/`
- `pipelines/spark-batch-quarterly/`
- `pipelines/spark-streaming/`
- `services/ai-assistant/`
- `tests/acceptance/`
- `tests/contracts/`
- `tests/e2e/`
- `workers/invoice/`
- `workers/notifications/`
