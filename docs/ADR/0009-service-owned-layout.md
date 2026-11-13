# ADR 0009: service-owned physical layout

Accepted on the restructuring branch, 2026-11-13. Supersedes ADR 0008's thin-wrapper placement; V3 functional requirements are unchanged.

Actual Auth, Orders, Stock, Payment, Catalogue and Analytics API implementations live in services/*-service/ with their own Dockerfiles/dependency inputs. Workers own their main implementations. Spark/lakehouse code lives in data/pipelines/lakehouse/. Generic error/auth/telemetry/resilience utilities live in libs/market-common; analytics domain helpers live in libs/market-analytics. There is no root compatibility package redirecting imports.

Explicit setuptools mappings in pyproject.toml support editable host installation; requirements-dev.txt includes that installation. Docker images copy only their relevant packages and shared libraries, with matching Python paths. The Saga orchestration functions live in orders_service.saga and are reused by the API and the actual worker loop, retaining the existing dependency on the Orders read model rather than changing business behavior during relocation.

Contracts move to contracts/, SQL migrations to data/migrations/, store validators/graph definitions to data/schemas/, React to ui/, Traefik to gateway/, and monitoring configurations to observability/. UnoPim and MinIO remain third-party infrastructure. PostgreSQL, MongoDB, Neo4j, Kafka and Redis are configured by root Compose; their persistent volume identities remain unchanged. CI orchestration remains in .github/workflows with ci/ as its documentation entry; tests remain independent under tests/.

Public URLs, Compose service names, schema roles, source fixtures, migration contents/checksums, secrets, Kafka topics and checkpoints are preserved. Only source/build locations, Python imports and independent local image tags change. Build all owned images before switching runtime code; start-platform.ps1 was updated accordingly. This is a physical-layout exception to the original scaffold, not a change to V3 acceptance criteria. Full empty-machine platform acceptance remains a separate unverified scope.

## Verification on 2026-11-13

- All custom API/worker images and the UI image built; the relocated runtime reached configured health checks. The platform verification script passed gateway/catalogue, monitoring and all active Prometheus targets.
- 235 Python unit checks, 30 UI unit checks, four real commerce checks (including last-unit concurrency), three catalogue checks, two analytics checks (including an actual backfill and financial/entity reconciliation), and three browser smoke checks passed.
- A separate empty-volume core project applied all 14 migrations and repeat-imported the tracked baseline with stable counts: 42 products and 163 graph relationships. Its containers were stopped and its private diagnostics/volumes retained locally.
- Public OpenAPI exports compared equal. Ruff, UI lint/typechecking/build, dependency compatibility, PowerShell parsing, local documentation file links and local-secret scanning passed.
- Before/after Compose comparison confirmed identical service identities, ports, environment values and named-volume definitions/mounts. Moved SQL migrations and seed CSV/JSONL contents retained their original bytes after line-ending normalization. Governing V3/V2 requirements and assignment text remain unchanged.

Live checks caught two relocation mistakes: a MongoDB collection identifier changed during import rewriting, and the smaller Orders image lacked the Saga orchestration dependency. The collection reference was restored; orchestration functions now live in orders_service.saga and the worker owns its loop. The affected checks were rerun successfully. No existing database volume, password, Kafka offset or checkpoint was reset. Retained test orders/warehouses remain available for audit.

Limits: focused live workflow checks were run, not every crash/recovery/browser scenario. Complete empty-machine UnoPim-to-frontend bootstrap and remote CI execution remain unverified; this restructure does not claim them complete. Source directory changes do not implement the remaining AI/invoice/notification requirements.
