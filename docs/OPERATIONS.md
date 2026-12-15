# Operations

Run commands from the repository root in PowerShell. For a new installation use [COLD_START.md](COLD_START.md); this guide assumes completed provisioning. Keep secrets, reports and backups under ignored local storage. Runtime contracts and ownership are in [architecture](ARCHITECTURE.md).

## Restart and stop

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-platform.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-platform.ps1
# Stop the retained platform:
docker compose --profile catalog --profile commerce --profile streaming --profile analytics --profile frontend --profile monitoring stop -t 60
```

Retain root `.env`, `infrastructure/unopim/.env`, named volumes, Kafka offsets, MinIO objects and Spark checkpoints. Do not regenerate credentials, run `down -v`, prune volumes, reseed or invoke UnoPim's destructive installer as a repair. Startup scripts may apply additive provisioning and resume existing work; inspect failures rather than resetting data.

## Verification

| Command | Scope and effects |
| --- | --- |
| `docker compose config --quiet` | Configuration syntax; does not prove connectivity |
| `scripts/verify-market.ps1` | Infrastructure authentication, health and persistence |
| `scripts/verify-platform.ps1` | Gateway/catalogue HTTP, monitoring endpoints and active Prometheus targets |
| `.venv/Scripts/python.exe scripts/check-contracts.py` | Compare public OpenAPI exports to executable apps |
| `scripts/verify-data.ps1` | Live database/seed integrity checks |
| `scripts/verify-catalog.ps1` | Catalogue/PIM integration and regressions |
| `scripts/verify-commerce.ps1` | Actual authenticated checkout using isolated verification stock |
| `scripts/verify-frontend.ps1` | Frontend/gateway smoke checks |
| `scripts/verify-analytics.ps1` | Source/serving reconciliation and authorization |
| `.venv/Scripts/python.exe scripts/verify-isolated-core.py` | New isolated core volumes, migrations and seed twice; not full platform bootstrap |

Invoke PowerShell scripts with `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\<name>.ps1`. Full suites such as `test-commerce.ps1`, `test-frontend.ps1` and `test-analytics.ps1 -WithRecovery` are intentional test campaigns: they may retain test records, pause workers, stop Kafka or simulate crashes. Never run recovery/browser/financial suites concurrently. No historical test total is a substitute for a current run.

## Catalogue and commerce

To publish a product, edit UnoPim, advance its source/publication revisions, return approval to DRAFT and validate/approve the current content. Example using the tracked CPU SKU:

```powershell
.\.venv\Scripts\python.exe scripts/pim-product.py MH-CPU-1001
# Optional immediate worker cycle:
docker compose --profile catalog run --rm --no-deps product-sync python workers/product-sync/main.py --once
```

Approving a product is a real authoring action; run it only for an intended revision. Public GraphQL reads published products. Inventory and frozen order snapshots remain owned by their APIs.

For interrupted checkout, inspect the existing order/status and durable Saga progress. Restore failed services and let the Saga retry its existing identities. Never manually replay a capture with another identity, release financially uncertain reservations or mark outbox events published. Payments remain simulated. [Saga design](ADR/0003-commerce-saga-outbox.md), [PIM publication design](ADR/0002-pim-publication.md).

## Analytics and monitoring

Use `start-analytics.ps1` / `stop-analytics.ps1` for the analytics pair. Queue backfills with `backfill-analytics.ps1` and quarterly reports with `run-quarterly-analytics.ps1 -Year 2025 -Quarter 1`. A single worker owns Delta writing; do not start another driver against the same paths. Keep the same bucket, checkpoint and broker history on restart. Missing Kafka offsets fail visibly; deleting checkpoints is not recovery.

Analytics freshness and reconciliation are exposed through the existing Analytics API and administration. A healthy process does not prove current Spark progress. [Lakehouse design](ADR/0005-lakehouse-analytics.md).

Monitoring interfaces and account sources are listed in the [root README](../README.md#local-access-and-accounts). Prometheus/Grafana/Alertmanager cover measured health, latency and alerts; OTel/Jaeger capture instrumented HTTP traces. Kafka trace propagation is not implemented. Missing samples must display unavailable. Technical log retention must preserve business/audit records.

## Backup and recovery

```powershell
.\.venv\Scripts\python.exe scripts/backup-platform.py
# Rehearse recovery into isolated targets, without overwriting live stores:
.\.venv\Scripts\python.exe scripts/backup-platform.py --restore-isolated
```

Private artifacts and generated restore targets are recorded under `.local/backups/<UTC-id>/`; never commit or publish that directory. PostgreSQL dumps use a consistent database snapshot; MongoDB/Neo4j and MinIO exports have their own validation. An active distributed system is not a single atomic cross-store snapshot. For coordinated disaster recovery, allow commerce work to settle and stop the analytics writer before exporting related stores; restart it afterward. Retain Kafka data and checkpoints with the lakehouse.

The four-store restore rehearsal does not establish an isolated UnoPim restore or a guaranteed RTO/RPO. The script also exports PIM configuration/database; do not infer successful PIM recovery from backup existence. [Recovery ADR](ADR/0006-operations-and-recovery.md), [dated rehearsal](archive/phase8-backup-recovery.md).

## Diagnose failures

Start with `docker compose ps -a` and `docker compose logs --tail 100 <service>`; keep logs private. Fix the first failing dependency. Port conflicts require auditing routes/scripts, not changing a single mapping. Blank/stale analytics may reflect stopped processing or fixture dates outside the selected range. JVM exits/build failures require checking Docker RAM/disk. For new-install failures, follow [resume guidance](COLD_START.md#failures-resume-and-safe-shutdown).

## Evidence and open work

[Archived reports](archive/README.md) retain implementation details and dated verification. The [V3 specification](MARKET_HARDWARE_CAHIER_DES_CHARGES_V3.md) remains the acceptance authority. The full empty-machine bootstrap must not be claimed verified. Invoice PDFs and confirmation e-mails (steps 20-21, `tests/integration/test_invoices_api.py`, `tests/integration/test_notifications_api.py`), the PC Build Solver and its assistant (steps 22-23) are implemented; start the optional LLM with `docker compose --profile ai up -d ollama` then `docker compose exec ollama ollama pull qwen2.5:1.5b`.
