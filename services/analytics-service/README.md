# Analytics service

Staff reports over committed lakehouse releases, operational alerts and server-side monitoring proxies. HTTP never runs Spark.

- Compose service: `analytics` — runs `uvicorn analytics_service.main:app --host 0.0.0.0 --port 8080`.
- Data ownership: separate `market_analytics` database through the read-only `market_analytics_api` role (alert columns only are writable). No cross-service SQL reads.
- Calls: Auth (staff session check), Prometheus, Alertmanager, Jaeger.

## Layout

```
analytics-service/
  requirements.txt  requirements.lock  Dockerfile  .env.example
  app/              imported as `analytics_service` (pyproject.toml and the Dockerfile map the name)
    main.py         creates the FastAPI application and includes the routers
    routers/        HTTP endpoints (public /api/... and service-to-service /internal/...)
    schemas/        Pydantic request/response models
    services/       business logic: transactions, idempotence, locking order
    clients/        calls to other services, with service tokens and circuit breakers
    repositories/   SQL / MongoDB / Cypher statements, run inside the caller's transaction
    models/         row and document shapes returned by the stores
    security/       authentication and role dependencies (401/403)
    core/           service identity, settings read from the environment, connections
    exceptions/     business errors rendered in the common error format
  tests/            unit tests that need no database or running services
```

`app/` keeps a unique import name per service because the root test suite imports every service in one
Python process; six packages all named `app` would collide.

Shared conventions (error format, correlation IDs, JWT checks, outbox events, telemetry) live in
`libs/market-common`. SQL migrations stay in `data/migrations/postgres`: most of them create tables, grants
and roles for several schemas at once, and the live database records each file's checksum, so they are not
split per service. See ADR 0010.

## Configuration

`.env.example` lists the variables this service reads. Compose supplies them from the root `.env`;
never commit real values.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest services/analytics-service/tests -q
```

Live workflow tests that need the running stack are under `tests/integration`. The public OpenAPI document
must stay equal to `contracts/openapi/` (checked by the tests here and by `scripts/check-contracts.py`).
