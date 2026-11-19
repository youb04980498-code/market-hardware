[CmdletBinding()]
param([Parameter(Mandatory=$true)][ValidateRange(2000,2100)][int]$Year,
      [Parameter(Mandatory=$true)][ValidateRange(1,4)][int]$Quarter,
      [int]$TimeoutSeconds = 900)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
# Step 12b: queue the job, then run the on-demand batch engine, which processes the queue and exits.
$root = (Get-Location).Path
$wait = Start-Job -ScriptBlock { param($dir, $y, $q, $t)
    Set-Location $dir
    & .\.venv\Scripts\python.exe -m market_analytics.cli quarterly --year $y --quarter $q --timeout $t
    if ($LASTEXITCODE -ne 0) { throw 'Quarterly materialization failed.' }
} -ArgumentList $root, $Year, $Quarter, $TimeoutSeconds
Start-Sleep -Seconds 3
& docker compose --profile batch run --rm lakehouse-batch
if ($LASTEXITCODE -ne 0) { Stop-Job $wait; throw 'Lakehouse batch run failed.' }
Receive-Job $wait -Wait -ErrorAction Stop