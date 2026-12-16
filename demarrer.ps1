# Start Market Hardware on Windows: first installation on a fresh clone, or restart.
# Usage (from the repository root):
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\demarrer.ps1 [-AvecIA]
[CmdletBinding()]
param([switch]$AvecIA)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker is not installed. Install Docker Desktop, start it, then rerun this script.'
}
$ErrorActionPreference = 'Continue'  # PowerShell 5.1 turns native stderr into errors when redirected
$os = & docker info --format '{{.OSType}}' 2>$null
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0 -or $os -ne 'linux') {
    throw 'Docker Desktop is not running (or is in Windows containers mode). Start it in Linux containers mode and rerun.'
}

# Host Python runs the provisioning scripts (database roles, PIM and MinIO accounts).
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host 'Creating the Python environment (.venv)...' -ForegroundColor Cyan
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 -m venv .venv; if ($LASTEXITCODE -ne 0) { & py -3 -m venv .venv } }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv .venv }
    if (-not (Test-Path $python)) { throw 'Python 3.12 is required: install it from https://www.python.org/downloads/ (tick "Add to PATH") and rerun.' }
}
& $python -c 'import sys; sys.exit(sys.version_info < (3, 12))'
if ($LASTEXITCODE -ne 0) { throw 'The .venv Python is older than 3.12. Delete the .venv folder, install Python 3.12 and rerun.' }

Write-Host 'Installing Python dependencies (fast when already installed)...' -ForegroundColor Cyan
& $python -m pip install --disable-pip-version-check -q -r requirements-dev.txt -r services/catalog-service/requirements.txt -r libs/market-common/requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed (check the internet connection).' }

$bootstrapArgs = @('scripts/bootstrap.py')
if ($AvecIA) { $bootstrapArgs += '--ia' }
& $python @bootstrapArgs
exit $LASTEXITCODE
