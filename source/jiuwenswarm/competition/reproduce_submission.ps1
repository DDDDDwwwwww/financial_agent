param(
    [Parameter(Mandatory = $true)][string]$PriceInput,
    [Parameter(Mandatory = $true)][string]$FactorDataDir,
    [Parameter(Mandatory = $true)][string]$OutputRoot
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$skill = Join-Path $repo 'competition\skills\quant-investment-workflow'
$python = if ($env:PYTHON) { $env:PYTHON } else { 'python' }
$live = Join-Path $OutputRoot 'live'
$backtest = Join-Path $OutputRoot 'backtest'
$final = Join-Path $OutputRoot 'final'

& $python "$skill\scripts\run_workflow.py" `
    --input $PriceInput --factor-data-dir $FactorDataDir --output $live `
    --mode live --formation-date 2026-07-02
if ($LASTEXITCODE -ne 0) { throw 'Live workflow failed.' }
& $python "$skill\scripts\run_workflow.py" `
    --input $PriceInput --factor-data-dir $FactorDataDir --output $backtest `
    --mode backtest --formation-date 2026-06-03 --test-days 20
if ($LASTEXITCODE -ne 0) { throw 'Backtest workflow failed.' }
& $python "$PSScriptRoot\finalize_submission.py" `
    --live-final "$live\final" --backtest-final "$backtest\final" --destination $final
if ($LASTEXITCODE -ne 0) { throw 'Final submission merge failed.' }

Write-Host "Reproducible final deliverables: $final"