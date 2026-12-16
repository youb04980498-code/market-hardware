# ADR 0010: one internal layout for every API service

Accepted, 2026-11-13. Extends ADR 0009 (where each service lives); this ADR fixes what is inside a service. V3 functional requirements are unchanged.

## Context

After ADR 0009 each API was a flat package whose `main.py` mixed routes, Pydantic models, SQL, calls to other services and business rules (200 to 260 lines per file). The course reference layout for a Python microservice uses `app/` with `routers/`, `schemas/`, `services/`, `clients/`, `repositories/`, `models/`, `security/`, `core/`, `exceptions/`, plus `tests/` and `.env.example` next to the Dockerfile.

## Decision

Auth, Orders, Stock, Payment, Catalog and Analytics all use that layout:

| Folder | Holds |
| --- | --- |
| `app/main.py` | FastAPI application creation and router registration |
| `routers/` | HTTP endpoints; public `/api/...` and `/internal/...` in separate modules where both exist |
| `schemas/` | Pydantic request/response models (GraphQL types for Catalog) |
| `services/` | Business logic: transaction boundaries, lock order, idempotence, the checkout Saga |
| `clients/` | Calls to other services through `market_common.remote` (service token, circuit breaker) |
| `repositories/` | SQL, MongoDB and Cypher statements, each run inside the caller's transaction |
| `models/` | `TypedDict` shapes of the rows/documents the store returns |
| `security/` | Authentication and role dependencies |
| `core/` | Service identity, settings from the environment, connections |
| `exceptions/` | Business error helpers rendered in the common error format |

Details:

- **Import names stay unique.** The folder is `app/`, but it is imported as `auth_service`, `orders_service`, `stock_service`, `payment_service`, `catalog_service` and `analytics_service`. The root test suite and `scripts/check-contracts.py` import every service in one process, where six packages named `app` would collide. `pyproject.toml` maps each name to its `app/` folder for the editable install; each Dockerfile creates a `<package> -> app` symlink inside the service folder, which the existing `PYTHONPATH` already covers.
- **Catalog is renamed** from `market_catalog` to `catalog_service` to match. The MongoDB database is still `market_catalog`.
- **Behaviour is unchanged.** Every SQL/Cypher statement, lock, transaction boundary, error code and HTTP status moved verbatim; only its location changed. Endpoint function names and Pydantic class names are kept, so OpenAPI operation IDs and component names do not change. `market_common.public_routes` now looks inside FastAPI 0.16x lazily included routers when it removes `/internal/` routes from the public document.
- **The Saga** moves from `orders_service.saga` to `orders_service.services.saga`; the order view it shares with the API is `orders_service.services.read_model`, which removes the former circular import.
- **Migrations stay central.** Most files in `data/migrations/postgres` create tables, grants and roles for several schemas at once (001, 002, 004, 006, 007), and the live database records each file name and checksum in `monitoring.schema_migrations`. Splitting them per service, or switching to Alembic, would rewrite applied history. Each service README points to the central folder.
- **SQLAlchemy is not introduced.** The services keep psycopg with explicit SQL, as CONTRIBUTING.md requires; `models/` therefore documents row shapes instead of ORM entities.
- **Tests.** Service-specific unit tests live in `services/<service>/tests/` (contract equality with `contracts/openapi`, request validation, business guards with clients stubbed). Cross-service live tests stay in `tests/integration`. CI runs `pytest tests/unit services`. Images exclude `services/*/tests`.

## Consequences

- Locating code follows the same path in every service, and SQL is reviewable separately from HTTP handling.
- More files per service (about 25 instead of 2 to 5).
- The import name differs from the folder name; READMEs, this ADR and `pyproject.toml` state the mapping.

## Verification on 2026-11-13

- Public OpenAPI exports compared equal for all six services after each service moved; the GraphQL SDL equals `contracts/graphql/catalog.graphql`.
- Compose configuration, Ruff (CI scope), dependency compatibility and the local-secret scan passed.
- `pytest tests/unit services`: 270 passed (the previous 235 plus contract, validation and guard tests per service).
- All eleven custom API/worker images rebuilt and were recreated on the existing volumes; every container reached its health check running the new modules (log-retention has no health check and stayed up).
- `scripts/test-commerce.ps1`: 319 unit/service/Phase 2/Phase 3 tests and 46 live Phase 4 checkout, Saga, recovery and Kafka outbox tests passed.
- `scripts/verify-platform.ps1` passed (gateway, catalogue health, Prometheus targets, Grafana, Jaeger); `/api/analytics/health` returned the current release and protected endpoints returned 401 without a token.

Not run: the analytics Spark backfill suite, browser (Playwright) suite and recovery-only campaigns. No volume, credential, Kafka offset or checkpoint was reset.

## Distribution packaging

The explicit setuptools package list includes each service's nested packages as well as its root alias. Mapping only the root in `package-dir` supports editable imports, but is insufficient to ship the new routers, services and repositories in a regular wheel. Keep nested package declarations aligned with their `__init__.py` directories; `test_distribution_includes_every_nested_package` checks this independently of editable imports. Docker's existing import aliases are unchanged.

Verified on 2026-11-13: the built wheel contains all 180 source Python files with identical contents, and all six API entry points import from its extracted contents in an isolated interpreter without editable-install hooks. The 12 targeted entry-point/package checks and Ruff passed. Existing live workflow campaigns were not rerun for this packaging-only fix.
