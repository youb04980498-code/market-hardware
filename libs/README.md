# Shared libraries

`market-common/market_common/` contains generic authentication/request/database transaction conventions, error handling, telemetry and resilience. It does not own any extra business schema. `market-analytics/market_analytics/` contains analytics domain models, serving queries and configuration/CLI helpers shared by the Analytics API and lakehouse worker. API handlers live in services/analytics-service and Spark implementations in data/pipelines/lakehouse.

Install the repository with `pip install -r requirements-dev.txt` for host scripts/tests. Explicit package mappings in pyproject.toml avoid root-level redirect packages. Runtime Dockerfiles copy only required owners/helpers and set their package paths.
