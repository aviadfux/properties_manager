# The daily job on the real data (docs/RUNBOOK.md): back up the database, then prepare the day's
# reminders. Windows Task Scheduler runs it (register-tasks.ps1). The log holds counts and file names
# only, never personal data: apps\api\var\logs\daily.log.
$ErrorActionPreference = "Continue"
$api = Resolve-Path "$PSScriptRoot\..\.."
$python = Join-Path $api ".venv\Scripts\python.exe"
Set-Location $api
$env:PM_ENV_FILE = ".env.real"
New-Item -ItemType Directory -Force "var\logs" | Out-Null
$log = "var\logs\daily.log"

function Write-Log($text) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $text" | Out-File -Append -Encoding utf8 $log }

docker compose -f compose.real.yaml --env-file .env.real up -d --wait *> $null
if ($LASTEXITCODE -ne 0) { Write-Log "FAILED: the database is not running (Docker Desktop?)"; exit 1 }

$failed = $false
foreach ($step in @("backup", "run-reminders")) {
    $out = & $python -m app.cli $step 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { $failed = $true; Write-Log "FAILED ${step}: $($out.Trim())" }
    else { Write-Log "$step  $($out.Trim())" }
}
if ($failed) { exit 1 }
