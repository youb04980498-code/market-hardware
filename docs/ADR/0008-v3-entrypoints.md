# ADR 0008: executable V3 entry points and shared implementations

Superseded for physical code placement by [ADR 0009](0009-service-owned-layout.md). Historical decision, 2026-11-13.

Compose starts service wrappers with Uvicorn `main:app --app-dir services/<service>`, workers through their main.py scripts, and analytics through `python -m pipelines.lakehouse.main`. Images include these paths and set PYTHONPATH=/app so script execution can resolve shared packages. Exec-form commands preserve signal delivery; wrappers call existing worker main functions without adding subprocesses.

Business logic remains in market_commerce, market_catalog and market_analytics. Moving implementations would add import churn without improving schema ownership. Credentials, health checks, ports, profiles and business behavior remain unchanged. Defaults in API/worker Dockerfiles match Compose. Tests and contract export tools may import implementation packages directly; runtime entry points are checked separately.

The root README is the layout map; docs/README.md identifies canonical guides and reserved scaffolds. Phase reports are historical records, never proof of current uptime. Empty-volume core-store verification is distinct from a full UnoPim/commerce/analytics bootstrap. The latter still requires separate-machine validation and human PIM provisioning; do not relabel it verified based on this change.

Validation on 2026-11-13: Compose configuration and six public contract exports passed; Ruff and local-secret scan passed; 224 existing unit checks passed, then 11 wrapper identity checks and three real commerce regressions passed. Isolated core bootstrap applied migrations 001–014 and repeat-imported 42 products/163 graph edges without count changes. Isolated containers were stopped, and their volumes retained. Full empty-machine platform acceptance remains outstanding.

The rebuilt APIs and workers reached their configured health checks through the V3 entry commands. `verify-platform.ps1` passed gateway/catalogue, Prometheus, Grafana and Jaeger readiness and all active Prometheus targets. No business volume, live credential, checkpoint or Kafka offset was reset. A manual CI workflow is supplied for isolated-core replay; no remote run is claimed.
