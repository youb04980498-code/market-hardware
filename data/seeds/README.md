# Phase 2 importer

Run scripts/initialize-data.ps1 from the repository root. phase2.py reads the tracked files directly under data/; no ZIP is used. It applies checksum-verified migrations, configures MongoDB validation/indexes, imports PostgreSQL, MongoDB and Neo4j, and preserves existing rows. Conflicting existing records fail without replacement. Credentials are read/generated directly in the ignored root .env.

Actions: .venv/Scripts/python.exe data/seeds/phase2.py all (or migrate, seed).
See ../../docs/archive/phase2-database-setup.md for mappings and limits.

## Volume for demonstrations

Two complementary sources, never mixed:

| Need | Tool | How data enters |
| --- | --- | --- |
| Past months (history, quarterly reports, Black Friday 2025) | `.venv/Scripts/python.exe data/seeds/history.py` | Deterministic import as the database owner with `market.seed_snapshot=on`, like the Phase 2 fixtures. Reserved IDs (orders > 1000000). No Kafka event is fabricated; Spark reads history through its snapshot export. Rerunning with the same arguments is a no-op. `--dry-run` prints the volume only. |
| Today (live dashboards, Kafka, Spark streaming, alerts) | `.venv/Scripts/python.exe scripts/simulate-traffic.py --spike` | Real `sim_` customers and checkouts through the gateway APIs only. `--spike` triggers the order-spike alert; sold-out lines are restocked by the operator. |

`PAYMENT_DECLINE_ABOVE_CENTS` (payments, default 0 = disabled) declines simulated payments above a server-side limit so that payment-failure alerts and Saga compensation appear in live traffic; the EFREI example uses 20000 (200 EUR). Payment-failure alerts only cover failures newer than `ALERT_PAYMENT_FAILURE_LOOKBACK_HOURS` (default 24), so imported history does not flood live operations.
