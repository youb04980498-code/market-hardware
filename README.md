# Market Hardware V3

A local e-commerce and data platform for computer hardware. Docker runs the application and stores; GitHub holds source, contracts and synthetic seed data.

Implemented: UnoPim publication to MongoDB/Neo4j; React storefront/admin; Auth, Orders, Inventory and simulated Payments; durable checkout Sagas/outboxes; Kafka, Spark/Delta analytics; monitoring, alerts and isolated recovery tooling. Automatic invoice PDFs and confirmation e-mails to Mailpit (steps 20-21, [ADR 0026](docs/ADR/0026-factures-pdf-automatiques.md), [ADR 0027](docs/ADR/0027-e-mails-de-confirmation.md)). PC Build Solver, storefront configurator and its local AI assistant (steps 22a-22b, [ADR 0028](docs/ADR/0028-pc-builder-solveur.md), [ADR 0029](docs/ADR/0029-assistant-ia-qwen.md); Ollama/Qwen in the optional `ai` profile, rule fallback without it). Local payments are simulated and the gateway uses loopback HTTP.

## Read this first

| Need | Canonical guide |
| --- | --- |
| First installation | [Cold start](docs/COLD_START.md) |
| Service layout, schemas and data flows | [Architecture](docs/ARCHITECTURE.md) |
| Restart, verify, monitor, back up or recover | [Operations](docs/OPERATIONS.md) |
| Defence file (French): subject, architecture, every step with its measurement, limits | [Dossier de soutenance](docs/DOSSIER-SOUTENANCE.md), technical file (17 pages) [Word](docs/rapport/Market-Hardware-Rapport.docx) / [PDF](docs/rapport/Market-Hardware-Rapport.pdf), slides [PowerPoint](docs/rapport/Market-Hardware-Soutenance.pptx) / [PDF](docs/rapport/Market-Hardware-Soutenance.pdf) |
| Requirements and design decisions | [V3 specification](docs/MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md), [ADRs](docs/ADR) |
| Volume dataset and Black Friday scenario | [Volume data](docs/volume-data.md) |
| Historical implementation evidence | [Archive](docs/archive/README.md) |

[Documentation index and reserved scaffolds](docs/README.md). [Contributor instructions](AGENTS.md).

## Prerequisites

- Windows, PowerShell 5.1+, Git and **Python 3.12** (`py -3.12` or `python`).
- Docker Desktop running **Linux containers** with its WSL2 backend and virtualization configured. Compose must support `include` (2.20+).
- Planning estimate for the full stack: **16 GB host RAM, preferably 24-32 GB; 10-12 GB available to Docker when possible; 4 CPU cores; 40 GB free disk** before data/backups grow. These are recommendations, not a measured cold-start minimum. Spark has a 2.5 GB container limit; Neo4j and Elasticsearch also consume JVM memory.
- Internet access for images, Python/npm packages, the pinned MinIO source build and Spark JARs. First builds can take considerable time.
- Host Node.js/npm is needed only for frontend development/browser tests; host Java 17 only for host Spark execution. The documented Docker startup supplies Node, Java, PHP and Go inside builds/containers.
- Free loopback ports: `3000, 5432, 6379, 7474, 7687, 8000, 8025, 8080, 9000, 9001, 9090, 9092, 9093, 16686, 27017`.

## Quick Start: first installation

Follow [the installation guide](docs/COLD_START.md) stage by stage. Copying `.env.example` alone is insufficient. It explains secret generation, base databases, migrations, seed loading, human UnoPim administration, publication, commerce and analytics provisioning.

**Verification boundary:** isolated fresh core databases and repeat seed imports passed on 2026-11-13. The complete empty-machine PIM-to-frontend bootstrap remains unverified. Retained-stack health does not prove that full path.

## Start an existing installation

Retain the original root/PIM environments and all volumes, then run from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-platform.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-platform.ps1
```

This assumes completed provisioning and enabled Kafka publication. Never replace populated-installation credentials with templates or reseed during routine restart. [Detailed checks and recovery](docs/OPERATIONS.md).

## Local access and accounts

| Interface | Address | Account source |
| --- | --- | --- |
| Storefront / administration | [Storefront](http://localhost:8080/) / [Admin](http://localhost:8080/admin) | `DEV_CUSTOMER_*` / `DEV_ADMIN_*` in root `.env` |
| UnoPim | [PIM admin](http://localhost:8000/admin) | Human admin created interactively; integration robot is separate |
| REST Swagger / OpenAPI | `http://localhost:8080/api/<service>/docs` / `openapi.json` | Services: `auth`, `orders`, `inventory`, `payments`, `analytics` |
| Catalogue | [GraphQL](http://localhost:8080/graphql) | Published reads; catalogue operations require staff/admin |
| Grafana | [Grafana](http://localhost:3000) | `admin`, `GRAFANA_ADMIN_PASSWORD` |
| Prometheus / Alertmanager | [Prometheus](http://localhost:9090) / [Alertmanager](http://localhost:9093) | Local development interfaces |
| Traces | [Jaeger](http://localhost:16686) | Local development interface |
| Neo4j | [Browser](http://localhost:7474), Bolt `127.0.0.1:7687` | `neo4j`, `NEO4J_PASSWORD` |
| MinIO | [Console](http://localhost:9001), S3 `127.0.0.1:9000` | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| PostgreSQL / MongoDB | `127.0.0.1:5432` / `127.0.0.1:27017` | Root `.env`; applications use restricted accounts |
| Mailpit | [Mailpit](http://localhost:8025) | Captured local mail (PIM and order confirmations with the invoice PDF); relays nothing |

Commerce provisioning creates separate admin/customer/second-customer accounts, retaining existing passwords. Historical disabled seed accounts cannot log in. `UNOPIM_*` credentials belong to product-sync, not a human admin. A fresh clone contains no `.local/LOCAL-ACCESS.md` or another machine's private credential notes.

## Verification

Use the [operations verification table](docs/OPERATIONS.md#verification). Readiness, business acceptance and recovery are separate checks. Tests may create retained records or deliberately interrupt workers; run them sequentially.

## Safe stop and restart

Use [the retained-state stop/restart procedure](docs/OPERATIONS.md#restart-and-stop). Never delete volumes or reset checkpoints to repair a startup problem.

## Repository layout

| Directory | Purpose |
| --- | --- |
| services/, workers/ | API and worker implementations, dependencies and Dockerfiles; each API has `app/` (routers, schemas, services, clients, repositories, models, security, core, exceptions), `tests/` and `.env.example` |
| libs/ | Shared utilities and analytics domain helpers |
| contracts/ | OpenAPI, GraphQL and event contracts |
| data/ | Schemas, migrations, fixtures, seeds and Spark/lakehouse pipelines |
| ui/ | React storefront/admin, Nginx and browser tests |
| infrastructure/ | UnoPim, MinIO build and third-party infrastructure |
| gateway/, observability/ | Traefik routes, metrics, dashboards, alerts and tracing |
| ci/, .github/workflows/ | CI documentation and executable GitHub Actions |
| scripts/, tests/ | Setup, operational tooling and automated checks |
| docs/ | Canonical guides, requirements, ADRs and historical archive |

## Runtime layout

The [entry-point map](docs/ARCHITECTURE.md#runtime-map) shows each V3 folder, implementation package and Compose service. Service and worker folders contain their actual implementation; shared utilities live under libs/. Ownership remains enforced through schema roles and public API boundaries.

## Contributing after the layout change

From the repository root, run `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt` to register service-owned Python packages. UI development runs from `ui/`. Rebuild the owned Compose images before restarting; use the unchanged service names and original environments/volumes. See [ADR 0009](docs/ADR/0009-service-owned-layout.md) for old-to-new ownership and [ADR 0010](docs/ADR/0010-service-internal-layout.md) for the folder layout inside each service. Unit tests: `.\.venv\Scripts\python.exe -m pytest tests/unit services -q`.
