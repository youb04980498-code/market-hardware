# Live demonstration for the jury, data platform part (steps 12 to 18). See scripts/demo_data.py and
# docs/evidence/GUIDE-SOUTENANCE.md.
#   .\scripts\demo-data.ps1                 pauses before each part, read-only
#   .\scripts\demo-data.ps1 -Auto           no pause
#   .\scripts\demo-data.ps1 -WithOutage     part 5 also stops Kafka 20 s while 3 orders are still paid
param([switch]$Auto, [switch]$WithOutage)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$health = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8080/api/orders/health' -TimeoutSec 10
if ($health.StatusCode -ne 200) { throw 'Gateway not ready: start the platform first (docker compose up).' }
$arguments = @('scripts/demo_data.py')
if ($Auto) { $arguments += '--auto' }
if ($WithOutage) { $arguments += '--with-outage' }
& .\.venv\Scripts\python.exe @arguments
exit $LASTEXITCODE
