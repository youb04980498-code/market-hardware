# Architecture and ownership

This guide describes the implemented runtime structure. The [V3 requirements](MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) define the target; [ADRs](ADR/) explain the design decisions. Unfinished components are listed in the root README. Historical evidence lives in [the archive](archive/).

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

Compose actually launches the thin entry points below. Shared packages contain the business logic; keeping the wrappers small avoids duplicating that logic. Docker images set PYTHONPATH=/app for worker scripts. See [ADR 0008](ADR/0008-v3-entrypoints.md).

| V3 entry point | Implementation | Compose service |
| --- | --- | --- |
| services/auth/main.py | market_commerce.auth | auth |
| services/orders/main.py | market_commerce.orders | orders |
| services/inventory/main.py | market_commerce.inventory | inventory |
| services/payments/main.py | market_commerce.payments | payments |
| services/catalog-graphql/main.py | market_catalog.api | catalog-graphql |
| services/analytics/main.py | market_analytics.api | analytics |
| workers/product-sync/main.py | market_catalog.sync | product-sync |
| workers/outbox-publisher/main.py | market_commerce.outbox | outbox-publisher |
| workers/checkout-saga/main.py | market_commerce.saga | checkout-saga |
| workers/log-retention/main.py | market_commerce.log_retention | log-retention |
| pipelines/lakehouse/main.py | market_analytics.worker | analytics-worker |


## Storage and boundaries

| Owner | Store and responsibility |
| --- | --- |
| Auth | market_db.auth: users, roles, sessions; market_auth_api |
| Orders | market_db.orders: customers, immutable purchase lines, Saga history; market_orders_api |
| Inventory | market_db.inventory: warehouses, physical/reserved stock; market_inventory_api |
| Payments | market_db.payments: simulated captures, refunds and financial audit; market_payments_api |
| Technical monitoring | market_db.monitoring: application logs and retention; not a fifth business schema |
| UnoPim | Separate PIM database: product authoring, revisions and approvals |
| Catalogue | MongoDB market_catalog.products: approved publication; Neo4j: validated compatibility with provenance |
| Analytics | Separate market_analytics PostgreSQL database and Delta data in MinIO; API reads materialized releases |

SQL schema definitions are [versioned migrations](../data/postgres/schema/migrations/); analytics migrations are under [data/analytics](../data/analytics/). Source fixtures and mappings are in [data](../data/README.md). Numeric product IDs remain stable across stores; money uses integer cents, timestamps use UTC, and Mongo IDs/prices use BSON Int64.

Each business service uses its own restricted schema role. Cross-service reads and commands use HTTP, not cross-schema joins. Analytics source export is a documented restricted read-only exception. UnoPim does not directly change commerce stock or prices frozen in past purchases.

## Contracts and workflows

Public REST documentation is served at `/api/<service>/docs` and `/api/<service>/openapi.json`. Tracked [OpenAPI exports](../data/contracts/openapi/) are checked against executable apps by `scripts/check-contracts.py`. Published catalogue reads use `/graphql`; product authoring belongs to UnoPim. [Catalogue contract](../data/contracts/catalog.graphql), [event contracts](../data/contracts/events/).

- Auth verifies active users/sessions and enforces customer/staff/admin authorization; access tokens remain in browser memory, refresh tokens in scoped HttpOnly cookies.
- Checkout freezes authoritative catalogue prices, uses durable idempotency and an Orders-owned Saga to reserve stock, capture simulated payment and commit inventory. Compensation retries releases/refunds after failures.
- Transactional outboxes commit with local business writes. The publisher marks delivery only after Kafka acknowledgement. Consumers need idempotent effects; delivery is at least once.
- Product-sync publishes approved revisions to MongoDB and validates compatibility provenance before Neo4j publication. Unapproved changes must not enter the public catalogue.
- A single analytics worker owns Delta writing, consumes Kafka using retained checkpoints, reconciles source snapshots and publishes versioned serving releases. Freshness is explicit; missing/stale metrics are not zero.

Implementation details and dated test evidence are retained in [phase reports](archive/). Use [operations](OPERATIONS.md) for executable checks rather than treating historical test counts as current readiness.
