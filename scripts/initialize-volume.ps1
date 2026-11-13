[CmdletBinding()]
param(
    [ValidateSet('bench','main')][string]$Target = 'bench',
    [switch]$WithInvoices,
    [switch]$SkipCatalog,
    [int]$PimLimit = 0,
    [double]$Scale = 1.0
)
# Volume dataset: deterministic generation, load and verification.
#   bench : isolated database market_volume (performance work, application untouched)
#   main  : application stores; catalogue authored in UnoPim then published by product-sync
$ErrorActionPreference='Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = '.\.venv\Scripts\python.exe'
& $python data/volume/generate.py --scale $Scale
if($LASTEXITCODE -ne 0){throw 'Volume dataset generation failed.'}
$arguments = @('data/seeds/volume.py','load','--target',$Target)
if($WithInvoices){$arguments += '--with-invoices'}
if($SkipCatalog){$arguments += '--skip-catalog'}
if($PimLimit -gt 0){$arguments += @('--pim-limit',$PimLimit)}
& $python @arguments
if($LASTEXITCODE -ne 0){throw 'Volume dataset load or verification failed.'}
