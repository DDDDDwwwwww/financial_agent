param(
  [Parameter(Mandatory=$true)][string]$Input,
  [Parameter(Mandatory=$true)][string]$FactorDataDir,
  [ValidateSet("live","backtest")][string]$Mode="live",
  [string]$Output="quant-workflow-output"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
python "$PSScriptRoot\skills\quant-investment-workflow\scripts\run_workflow.py" --input $Input --factor-data-dir $FactorDataDir --mode $Mode --output (Join-Path $Root $Output)
