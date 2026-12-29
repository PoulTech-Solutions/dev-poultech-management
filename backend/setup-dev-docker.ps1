# Local dev Docker — prerequisites + quick commands (Windows).
# Run from: dev-poultech-management\backend
#   .\setup-dev-docker.ps1
#   .\setup-dev-docker.ps1 -BootstrapData   # after stack is up: identity + geo + NECC

param(
    [switch]$BootstrapData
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
    Write-Host "Start stack:" -ForegroundColor Cyan
    Write-Host "  docker compose up -d postgres redis"
    Write-Host "  docker compose --profile app up -d --build"
    Write-Host ""
    Write-Host "Minimum data (roles/RBAC):" -ForegroundColor Cyan
    Write-Host "  docker compose exec api python -m scripts.seed_identity"
    Write-Host ""
    Write-Host "Recommended dev data (geo + egg rates + marketplace demo):" -ForegroundColor Cyan
    Write-Host "  docker compose exec api python -m scripts.bootstrap_dev --all"
    Write-Host ""
    Write-Host "Frontend (from frontend/deploy):" -ForegroundColor Cyan
    Write-Host "  docker compose -f docker-compose.dev.yml --env-file ..\.env up -d"
    Write-Host "  Open http://localhost:8088"

    if ($BootstrapData) {
        Write-Host "Running bootstrap_dev --all in api container..." -ForegroundColor Yellow
        docker compose exec api python -m scripts.bootstrap_dev --all
    }
} finally {
    Pop-Location
}