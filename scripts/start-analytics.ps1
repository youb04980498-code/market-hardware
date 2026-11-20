[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
& .\.venv\Scripts\python.exe -c "from market_analytics.config import env; assert env().get('KAFKA_ENABLED') == '1', 'Start commerce with -WithKafka before analytics.'"
if ($LASTEXITCODE -ne 0) { throw 'Existing outbox publication must be enabled using start-commerce.ps1 -WithKafka.' }
& docker compose --profile analytics config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Invalid Compose configuration.' }
# Step 16: an existing log still in the container layer is first moved to the kafkadata volume (no-op otherwise).
& .\.venv\Scripts\python.exe scripts/migrate-kafka-log-dir.py
if ($LASTEXITCODE -ne 0) { throw 'Kafka log migration failed; the former container was left unchanged.' }
# Reuse the existing broker and storage; never recreate commerce or reset volumes.
& docker compose --profile streaming up -d --no-deps --wait --wait-timeout 180 kafka minio
if ($LASTEXITCODE -ne 0) { throw 'Kafka or MinIO unavailable.' }
# Step 16: explicit retention per topic, so that the log a replay needs is kept (ADR 0023).
& .\.venv\Scripts\python.exe scripts/configure-kafka-retention.py
if ($LASTEXITCODE -ne 0) { throw 'Kafka retention configuration failed.' }
$storageReady = $false
for ($attempt=0; $attempt -lt 30; $attempt++) {
    try { $null = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:9000/minio/health/ready' -TimeoutSec 3; $storageReady = $true; break }
    catch { Start-Sleep -Seconds 1 }
}
if (-not $storageReady) { throw 'MinIO S3 readiness failed.' }
& .\.venv\Scripts\python.exe scripts/configure-analytics.py
if ($LASTEXITCODE -ne 0) { throw 'Analytics provisioning failed.' }
# Step 12a: one MinIO account per lakehouse engine (secrets written to .env only).
& .\.venv\Scripts\python.exe scripts/configure-lakehouse-access.py
if ($LASTEXITCODE -ne 0) { throw 'Lakehouse access provisioning failed.' }
& docker compose --profile analytics --profile batch build analytics-worker analytics
if ($LASTEXITCODE -ne 0) { throw 'Analytics image build failed.' }
# The API reports 503 until the first serving release is published, so the batch job below runs
# before the API starts (its healthcheck would otherwise give up during a cold-start refresh).
& docker compose --profile analytics up -d --no-deps --wait --wait-timeout 900 analytics-worker
if ($LASTEXITCODE -ne 0) { throw 'Analytics worker readiness failed; inspect analytics-worker logs.' }
# Step 12b: the worker only streams; the on-demand batch job publishes the serving release, then exits.
& docker compose --profile batch run --rm lakehouse-batch
if ($LASTEXITCODE -ne 0) { throw 'Lakehouse batch refresh failed; inspect its output.' }
& docker compose --profile analytics up -d --no-deps --wait --wait-timeout 180 analytics
if ($LASTEXITCODE -ne 0) { throw 'Analytics API readiness failed; inspect analytics logs.' }
& docker compose restart traefik
if ($LASTEXITCODE -ne 0) { throw 'Gateway reload failed.' }
Write-Host 'Analytics running. Verify with scripts/verify-analytics.ps1.'
