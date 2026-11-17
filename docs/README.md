# Documentation

Read the [root overview](../README.md) first, then choose a guide:

| Guide | Owns |
| --- | --- |
| [Installation](COLD_START.md) | Prerequisites, first initialization, secrets and cold-start evidence |
| [Architecture](ARCHITECTURE.md) | Runtime map, service/schema ownership, APIs and data flows |
| [Operations](OPERATIONS.md) | Retained-state startup, verification, publication, monitoring and recovery |
| [V3 requirements](MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) and [ADRs](ADR) | Acceptance criteria and design decisions |
| [Black Friday and logistics evidence](evidence/RAPPORT.md) | Before/after report, [compliance matrix](evidence/matrice-conformite.md) and [jury demo guide](evidence/GUIDE-SOUTENANCE.md) (steps 1 to 10) |
| [Historical archive](archive/README.md) | Phase reports, original scaffolds and dated evidence |

Edit the owning guide when behavior changes; link to it elsewhere rather than repeating procedures. Contracts, migrations, Compose and executable checks are authoritative implementation inputs. Design-system files and assignment/older specification documents remain references, not additional startup guides. The full empty-machine bootstrap remains unverified; the installation guide states exactly what the isolated core check proves.

## Reserved folders

These empty V3 scaffolds are **not implemented in these directories**; implemented runtime locations are mapped in the root README. Their `.gitkeep` files intentionally preserve the scaffold.

- `data/pipelines/click-generator/`
- `ui/src/features/catalog/`
- `ui/src/features/observability/`
- `ui/src/features/orders/`
- `ui/src/features/overview/`
- `data/pipelines/quality/`
- `data/pipelines/batch/`
- `data/pipelines/streaming/`
- `services/ai-assistant/`
- `tests/acceptance/`
- `tests/contracts/`
- `tests/e2e/`
- `workers/invoice/`
- `workers/notifications/`
