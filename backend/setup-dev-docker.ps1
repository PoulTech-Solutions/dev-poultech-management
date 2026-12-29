# Local dev Docker — prerequisites + stack bring-up (Windows).
# Run from: dev-poultech-management\backend
#   .\setup-dev-docker.ps1
#   .\setup-dev-docker.ps1 -BootstrapData   # after stack is up: bootstrap_dev --all
#   .\setup-dev-docker.ps1 -BringUp          # prereqs + compose + bootstrap (team first run)

param(
    [switch]$BootstrapData,
    [switch]$BringUp
)

$ErrorActionPreference = "Stop"
$Backend = $PSScriptRoot
$RepoRoot = Split-Path $Backend -Parent

if (-not (Test-Path "$Backend\.env")) {
    Copy-Item "$Backend\.env.example" "$Backend\.env"
    Write-Host "Created backend/.env from .env.example — review OTP_HMAC_SECRET and DB URLs."
}

Push-Location $RepoRoot
try {
    python scripts\gen_keys.py
} finally {
    Pop-Location
}

Push-Location $Backend
try {
    python -m scripts.check_docker_prereqs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host ""
    Write-Host "Stack (api + migrate + worker + beat for billing/subscription expiry):" -ForegroundColor Cyan
    Write-Host "  docker compose up -d postgres redis"
    Write-Host "  docker compose --profile app up -d --build"
    Write-Host ""
    Write-Host "One-shot data after first migrate (roles, India geo gzip, Refer & Earn defaults, NECC, marketplace demo):" -ForegroundColor Cyan
    Write-Host "  docker compose exec api python -m scripts.bootstrap_dev --all"
    Write-Host ""
    Write-Host "Frontend (from frontend/deploy):" -ForegroundColor Cyan
    Write-Host "  docker compose -f docker-compose.dev.yml --env-file ..\.env up -d"
    Write-Host "  Open http://localhost:8088"
    Write-Host ""
    Write-Host "Verify: GET http://localhost:8000/health/ready" -ForegroundColor DarkGray

    if ($BringUp) {
        Write-Host "BringUp: starting postgres, redis, app profile (migrate, api, worker, beat)..." -ForegroundColor Yellow
        docker compose up -d postgres redis
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        docker compose --profile app up -d --build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Host "Waiting for API health..." -ForegroundColor Yellow
        $ok = $false
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Seconds 3
            try {
                $r = Invoke-WebRequest -Uri "http://localhost:8000/health/ready" -UseBasicParsing -TimeoutSec 5
                if ($r.StatusCode -eq 200) { $ok = $true; break }
            } catch { }
        }
        if (-not $ok) {
            Write-Host "API not ready yet — run bootstrap manually when /health/ready is 200:" -ForegroundColor Red
            Write-Host "  docker compose exec api python -m scripts.bootstrap_dev --all"
            exit 1
        }
        Write-Host "Running bootstrap_dev --all..." -ForegroundColor Yellow
        docker compose exec api python -m scripts.bootstrap_dev --all
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Host "BringUp finished." -ForegroundColor Green
    } elseif ($BootstrapData) {
        Write-Host "Running bootstrap_dev --all in api container..." -ForegroundColor Yellow
        docker compose exec api python -m scripts.bootstrap_dev --all
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} finally {
    Pop-Location
}