# Live demonstration for the jury (step 10). See scripts/demo_jury.py and docs/evidence/GUIDE-SOUTENANCE.md.
#   .\scripts\demo-jury.ps1              pauses before each part, 4 s between parcel steps
#   .\scripts\demo-jury.ps1 -Auto        no pause
#   .\scripts\demo-jury.ps1 -StepSeconds 8
param([switch]$Auto, [double]$StepSeconds = 4)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$health = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8080/api/orders/health' -TimeoutSec 10
if ($health.StatusCode -ne 200) { throw 'Gateway not ready: start the platform first (docker compose up).' }
$arguments = @('scripts/demo_jury.py', '--step-seconds', $StepSeconds)
if ($Auto) { $arguments += '--auto' }
& .\.venv\Scripts\python.exe @arguments
exit $LASTEXITCODE
