# Versioned contracts

- `openapi/`: exported public Auth, Orders, Inventory, Payments, Analytics and catalogue-operations schemas. Run `python scripts/check-contracts.py` after installing requirements-dev.txt to detect drift from executable apps.
- `graphql/catalog.graphql`: the published read-only catalogue contract. Authoring belongs to UnoPim.
- `events/`: versioned Kafka envelope and domain event contracts. Topic identities, integer-cent money, UTC timestamps and stable product IDs are retained by the restructuring. `invoice.ready.v1.schema.json` is the payload of the invoice event published on `market.payments.v1` (step 20).

These implemented contracts and the [V3 specification](../docs/MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) are distinct: requirements must not be claimed implemented merely because they appear in the specification (the PC Build Solver and its assistant are: `openapi/ai.v1.json`) merely because they appear in the target specification. See [architecture](../docs/ARCHITECTURE.md) for ownership and [operations](../docs/OPERATIONS.md) for verification.
