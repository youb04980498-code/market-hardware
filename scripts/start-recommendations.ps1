[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose -f compose.recommendations.yml up -d --build --wait
if ($LASTEXITCODE -ne 0) { throw 'Recommendation service did not become healthy. Existing services were not recreated.' }
Write-Host 'Recommendation API: http://localhost:8091/docs (authentication required for business requests).'
Write-Host 'UI: cd ui; npm ci; npm run dev -- --port 5174 --strictPort'
