param(
    [Parameter(Mandatory = $true)][string]$TeamName,
    [Parameter(Mandatory = $true)][string]$CompetitionDataDir,
    [Parameter(Mandatory = $true)][string]$DeliverableSource
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$SubmissionRoot = Split-Path -Parent (Split-Path -Parent $Repo)
$Stage = Join-Path $SubmissionRoot "submission-build\$TeamName"
$Zip = Join-Path $SubmissionRoot "$TeamName.zip"
if (-not (Test-Path -LiteralPath $CompetitionDataDir -PathType Container)) { throw "Competition data directory does not exist: $CompetitionDataDir" }
if (-not (Test-Path -LiteralPath $DeliverableSource -PathType Container)) { throw "Final deliverables directory does not exist: $DeliverableSource" }
$portfolioSource = Join-Path $DeliverableSource 'submission\Portfolio.json'
$sampleReportDirectory = -join [char[]](0x4E2A, 0x80A1, 0x6295, 0x8D44, 0x7814, 0x62A5)
$reportsSource = Join-Path (Join-Path $DeliverableSource 'submission') $sampleReportDirectory
if (-not (Test-Path -LiteralPath $portfolioSource -PathType Leaf)) { throw "Missing sample-compatible Portfolio.json: $portfolioSource" }
if (-not (Test-Path -LiteralPath $reportsSource -PathType Container)) { throw "Missing sample-compatible report directory: $reportsSource" }
if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
New-Item -ItemType Directory -Path "$Stage\source", "$Stage\patches", "$Stage\deliverables", "$Stage\data" -Force | Out-Null
Copy-Item -LiteralPath $Repo -Destination "$Stage\source\jiuwenswarm" -Recurse -Force
Get-ChildItem -LiteralPath "$Stage\source\jiuwenswarm" -Recurse -Directory -Force | Where-Object { $_.Name -in @('__pycache__', '.pytest_cache', '.git', '.venv', 'node_modules') } | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath "$Stage\source\jiuwenswarm" -Recurse -File -Force | Where-Object { $_.Extension -in @('.pyc', '.pyo') } | Remove-Item -Force
Copy-Item -LiteralPath "$SubmissionRoot\patches\jiuwenswarm-resource-telemetry.patch" -Destination "$Stage\patches\jiuwenswarm-resource-telemetry.patch" -Force
Copy-Item -LiteralPath "$SubmissionRoot\FRAMEWORK_OPTIMIZATION.md", "$SubmissionRoot\DATA_POLICY.md", "$SubmissionRoot\README.md", "$SubmissionRoot\LICENSE", "$SubmissionRoot\OPEN_SOURCE_SOFTWARE_NOTICE.md" -Destination $Stage
Copy-Item -LiteralPath $CompetitionDataDir -Destination "$Stage\data\competition-data" -Recurse -Force
Copy-Item -LiteralPath $DeliverableSource -Destination "$Stage\deliverables\final" -Recurse -Force
Copy-Item -LiteralPath $portfolioSource -Destination "$Stage\Portfolio.json" -Force
Copy-Item -LiteralPath $reportsSource -Destination (Join-Path $Stage $sampleReportDirectory) -Recurse -Force
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip -Force }
Compress-Archive -LiteralPath $Stage -DestinationPath $Zip -CompressionLevel Optimal
Write-Host $Zip