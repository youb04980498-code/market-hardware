# Architecture and ownership

This guide describes the implemented runtime structure. The [V3 requirements](MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) define the target; [ADRs](ADR) explain the design decisions. Unfinished components are listed in the root README. Historical evidence lives in [the archive](archive).

```mermaid
flowchart LR
  Browser --> Gateway[Traefik]
  Gateway --> Web[React / Nginx]
  Gateway --> Commerce[Auth / Orders / Inventory / Payments]
  Gateway --> Catalog[Catalogue GraphQL]
  Gateway --> Analytics[Analytics API]
  Commerce --> PG[(PostgreSQL market_db)]
  PIM[UnoPim + dedicated PostgreSQL / Redis / Elasticsearch] --> Sync[Product-sync: approved revisions]
  Sync --> Mongo[(MongoDB)]
  Sync --> Neo[(Neo4j)]
  Catalog --> Mongo
  Catalog --> Neo
  Commerce -->|HTTP catalogue reads| Catalog
  PG -->|schema-owned outboxes| Publisher[Outbox publisher]
  Publisher --> Kafka
  Kafka --> Spark[Spark worker]
  PG -->|restricted read-only export| Spark
  Catalog -->|published product reads| Spark
  Spark --> Lake[(MinIO / Delta)]
  Spark --> Serving[(PostgreSQL market_analytics)]
  Serving --> Analytics
  APIs[Instrumented APIs] --> OTel[OTel Collector / Jaeger]
  Metrics[API metrics / exporters / gateway] --> Prom[Prometheus / Alertmanager]
  Prom --> Grafana
```

## Runtime map

Business code lives with its owner; `main.py` is the implementation, not a root-package re-export. Each API and worker has its own Dockerfile and image. Host scripts/tests install the explicit package mappings with `pip install -r requirements-dev.txt`; containers expose each service `app/` folder under its package name through a symlink and PYTHONPATH. [Layout decision](ADR/0009-service-owned-layout.md).

| Owner | Actual code | Compose name |
| --- | --- | --- |
| auth | `services/auth-service` / `auth_service.main:app` | `auth` |
| orders | `services/orders-service` / `orders_service.main:app` | `orders` |
| inventory | `services/stock-service` / `stock_service.main:app` | `inventory` |
| payments | `services/payment-service` / `payment_service.main:app` | `payments` |
| catalog-graphql | `services/catalog-service` / `catalog_service.main:app` | `catalog-graphql` |
| product-sync | `workers/product-sync` / `product_sync.main` | `product-sync` |
| outbox-publisher | `workers/outbox-publisher` / `outbox_publisher.main` | `outbox-publisher` |
| checkout-saga | `workers/checkout-saga` / `checkout_saga.main` | `checkout-saga` |
| log-retention | `workers/log-retention` / `log_retention.main` | `log-retention` |
| invoice-worker | `workers/invoice` / `invoice_worker.main` (Payments-owned, reuses `payment_service`) | `invoice-worker` |
| ai-assistant | `services/ai-assistant` / `ai_service.main:app` (PC Build Solver and assistant; no database, Neo4j READ mode) | `ai-assistant` |
| ollama | `ollama/ollama` image, model `qwen2.5:1.5b` (optional profile `ai`; reads and explains, never decides) | `ollama` |
| notification-worker | `workers/notifications` / `notification_worker.main` (Payments-owned, SMTP to Mailpit) | `notification-worker` |
| analytics | `services/analytics-service` / `analytics_service.main:app` | `analytics` |
| analytics-worker | `data/pipelines/lakehouse` / `market_lakehouse.main` | `analytics-worker` |

Shared infrastructure helpers are in `libs/market-common/market_common/`. Analytics domain models, serving queries and connection helpers are in `libs/market-analytics/market_analytics/`; API handlers are in `services/analytics-service/`, and Spark implementations are in `data/pipelines/lakehouse/`. The checkout Saga lives in `orders_service.services.saga`, reused by the API and the `checkout-saga` worker loop, and keeps its Orders read-model dependency; no cross-schema access was introduced.

Inside each service, `app/` (imported as the `*_service` package) follows one layout: `main.py`, `routers/`, `schemas/`, `services/`, `clients/`, `repositories/`, `models/`, `security/`, `core/` and `exceptions/`, with unit tests in the service `tests/` folder and its variables in `.env.example`. Routers hold no SQL; repositories run statements inside transactions opened by `services/`, so lock order and transaction boundaries stay visible in one place. [Internal layout decision](ADR/0010-service-internal-layout.md).

## Storage and boundaries

| Owner | Store and responsibility |
| --- | --- |
| Auth | market_db.auth: users, roles, sessions; market_auth_api |
| Orders | market_db.orders: customers, immutable purchase lines, Saga history; market_orders_api |
| Inventory | market_db.inventory: warehouses, physical/reserved stock; market_inventory_api |
| Payments | market_db.payments: simulated captures, refunds, invoices and financial audit; market_payments_api. Invoice PDFs in the private MinIO bucket `market-invoices` (step 20, ADR 0026) |
| Technical monitoring | market_db.monitoring: application logs and retention; not a fifth business schema |
| UnoPim | Separate PIM database: product authoring, revisions and approvals |
| Catalogue | MongoDB market_catalog.products: approved publication; Neo4j: validated compatibility with provenance |
| Analytics | Separate market_analytics PostgreSQL database and Delta data in MinIO; API reads materialized releases |

SQL schema definitions are [versioned migrations](../data/migrations/postgres); analytics migrations are under [data/migrations/analytics](../data/migrations/analytics). Source fixtures and mappings are in [data](../data/README.md). Numeric product IDs remain stable across stores; money uses integer cents, timestamps use UTC, and Mongo IDs/prices use BSON Int64.

Each business service uses its own restricted schema role. Cross-service reads and commands use HTTP, not cross-schema joins. Analytics source export is a documented restricted read-only exception. UnoPim does not directly change commerce stock or prices frozen in past purchases.

## Contracts and workflows

Public REST documentation is served at `/api/<service>/docs` and `/api/<service>/openapi.json`. Tracked [OpenAPI exports](../contracts/openapi) are checked against executable apps by `scripts/check-contracts.py`. Published catalogue reads use `/graphql`; product authoring belongs to UnoPim. [Catalogue contract](../contracts/graphql/catalog.graphql), [event contracts](../contracts/events).

- Auth verifies active users/sessions and enforces customer/staff/admin authorization; access tokens remain in browser memory, refresh tokens in scoped HttpOnly cookies.
- Checkout freezes authoritative catalogue prices, uses durable idempotency and an Orders-owned Saga to reserve stock, capture simulated payment and commit inventory. Compensation retries releases/refunds after failures.
- Transactional outboxes commit with local business writes. The publisher marks delivery only after Kafka acknowledgement. Consumers need idempotent effects; delivery is at least once.
- Product-sync publishes approved revisions to MongoDB and validates compatibility provenance before Neo4j publication. Unapproved changes must not enter the public catalogue.
- A single analytics worker owns Delta writing, consumes Kafka using retained checkpoints, reconciles source snapshots and publishes versioned serving releases. Freshness is explicit; missing/stale metrics are not zero.

Implementation details and dated test evidence are retained in [phase reports](archive). Use [operations](OPERATIONS.md) for executable checks rather than treating historical test counts as current readiness.
