# Starts the system on the real data on this computer (docs/RUNBOOK.md):
# the database (Docker), the latest migrations, then the API, which also serves the manager app at
# http://localhost:8000. Stop it with Ctrl+C; the database keeps running in Docker.
#   powershell -ExecutionPolicy Bypass -File apps\api\scripts\real\start.ps1
$ErrorActionPreference = "Stop"
$api = Resolve-Path "$PSScriptRoot\..\.."
$python = Join-Path $api ".venv\Scripts\python.exe"
Set-Location $api
$env:PM_ENV_FILE = ".env.real"

if (-not (Test-Path ".env.real")) { throw "No .env.real: run  .venv\Scripts\python.exe -m app.cli init-real-env  first." }
if (-not (Test-Path "..\admin\dist\index.html")) { throw "The app is not built: run  npm run build  in apps\admin first." }

docker compose -f compose.real.yaml --env-file .env.real up -d --wait
if ($LASTEXITCODE -ne 0) { throw "The database did not start. Is Docker Desktop running?" }

& $python -m app.cli setup
if ($LASTEXITCODE -ne 0) { throw "Database setup failed." }

& $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
