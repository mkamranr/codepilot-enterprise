<#
.SYNOPSIS
  Local development on Windows without Docker.

.EXAMPLE
  .\scripts\dev.ps1 init        # install deps, create backend/.env with generated dev secrets
  .\scripts\dev.ps1 up          # services + migrations + API + worker + web, each in its own window
  .\scripts\dev.ps1 check       # lint, typecheck, tests, contract and air-gap checks (what CI should run)
  .\scripts\dev.ps1 e2e         # browser end-to-end suite (built UI + real backend, fake GitLab/LLM, Chrome)

  Individual pieces: services | migrate | api | worker | web | test | check | e2e
#>
param([Parameter(Position = 0)][ValidateSet("init", "up", "services", "migrate", "api", "worker", "web", "test", "check", "e2e")][string]$Task = "up")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$ServicesEnv = Join-Path $Root ".dev-services.env"

function Import-ServicesEnv {
  if (-not (Test-Path $ServicesEnv)) { throw "Backing services are not running. Start them with: .\scripts\dev.ps1 services" }
  Get-Content $ServicesEnv | ForEach-Object { if ($_ -match "^([A-Z_]+)=(.*)$") { Set-Item "env:$($Matches[1])" $Matches[2] } }
}

# Windows PowerShell 5.1 does not fail on native-command exit codes; stop on the first failing step.
function Invoke-Step([scriptblock]$Step) { & $Step; if ($LASTEXITCODE) { Pop-Location; exit $LASTEXITCODE } }

function Start-Window([string]$Name, [string]$Command) {
  Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle='codepilot $Name'; & '$PSCommandPath' $Command"
}

switch ($Task) {
  "init" {
    Push-Location $Backend; uv sync; Pop-Location
    Push-Location $Frontend; npm install; Pop-Location
    $envFile = Join-Path $Backend ".env"
    if (-not (Test-Path $envFile)) {
      $secret = { -join ((1..48) | ForEach-Object { [char[]]"abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789" | Get-Random }) }
      @(
        "APP_ENV=development", "APP_URL=http://localhost:5173", "COOKIE_SECURE=false", "LOG_JSON=false",
        "ENCRYPTION_KEY=$(& $secret)", "SESSION_SECRET=$(& $secret)",
        "REPOSITORY_DATA_DIR=$Root\.tmp\repositories", "EXECUTION_DATA_DIR=$Root\.tmp\execution",
        "# Point at a GitLab you can reach (or configure it later in Administration):",
        "GITLAB_BOOTSTRAP_BASE_URL=", "GITLAB_BOOTSTRAP_CLIENT_ID=", "GITLAB_BOOTSTRAP_CLIENT_SECRET="
      ) | Set-Content $envFile
      Write-Host "Created $envFile"
    }
  }
  "services" { Push-Location $Backend; uv run python ..\scripts\development\dev_services.py; Pop-Location }
  "migrate" { Import-ServicesEnv; Push-Location $Backend; uv run alembic upgrade head; Pop-Location }
  "api" { Import-ServicesEnv; Push-Location $Backend; uv run uvicorn --factory app.main:create_app --reload --port 8000; Pop-Location }
  "worker" {
    # solo pool: Windows has no fork. mingle/gossip need Redis features the in-memory dev Redis lacks.
    Import-ServicesEnv; Push-Location $Backend
    uv run celery -A app.workers.celery_app worker --pool solo --without-mingle --without-gossip -Q workflows,maintenance -l info
    Pop-Location
  }
  "web" { Push-Location $Frontend; npm run dev; Pop-Location }
  "up" {
    Remove-Item $ServicesEnv -ErrorAction SilentlyContinue  # stale if services were killed rather than stopped
    Start-Window "services" "services"
    for ($i = 0; $i -lt 60 -and -not (Test-Path $ServicesEnv); $i++) { Start-Sleep -Seconds 1 }
    & $PSCommandPath migrate
    Start-Window "api" "api"
    Start-Window "worker" "worker"
    Start-Window "web" "web"
    Write-Host "Open http://localhost:5173  (API on :8000, proxied under /api)"
  }
  "test" {
    Push-Location $Backend; Invoke-Step { uv run pytest -q }; Pop-Location
    Push-Location $Frontend; Invoke-Step { npm test }; Pop-Location
  }
  "check" {
    Push-Location $Backend
    Invoke-Step { uv run ruff check . ..\scripts ..\evaluation }
    Invoke-Step { uv run pytest -q }
    Invoke-Step { uv run python ..\scripts\development\check_api_paths.py }
    Pop-Location
    Push-Location $Frontend
    foreach ($s in "typecheck", "lint", "test", "build", "check:airgap") { Invoke-Step { npm run $s } }
    Pop-Location
  }
  "e2e" { Push-Location $Backend; Invoke-Step { uv run python ..\scripts\e2e\run_e2e.py }; Pop-Location }
}
