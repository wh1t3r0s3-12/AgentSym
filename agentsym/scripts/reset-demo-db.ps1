# Reset the AgentSym demo database to a pristine seeded baseline.
# Usage: .\scripts\reset-demo-db.ps1
# Honors $env:AGENTSYM_DB_PATH; otherwise resets backend\agentsym.sqlite3.

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
$Backend = Join-Path $Root "backend"

if ($env:AGENTSYM_DB_PATH) {
    $DbPath = $env:AGENTSYM_DB_PATH
} else {
    $DbPath = Join-Path $Backend "agentsym.sqlite3"
}

Write-Host "Resetting AgentSym demo DB: $DbPath" -ForegroundColor Cyan

# Remove the SQLite file plus any WAL/SHM sidecars so no stale state survives.
foreach ($suffix in @("", "-wal", "-shm")) {
    $target = "$DbPath$suffix"
    if (Test-Path $target) {
        Remove-Item $target -Force
        Write-Host "  removed $target" -ForegroundColor DarkGray
    }
}

# Pick the backend venv python if present, else fall back to system python.
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }

Write-Host "Seeding fresh baseline..." -ForegroundColor Cyan
& $Python (Join-Path $Backend "scripts\seed_demo.py")
if ($LASTEXITCODE -ne 0) {
    Write-Host "Seed failed (exit $LASTEXITCODE)." -ForegroundColor Red
    exit $LASTEXITCODE
}
Write-Host "Demo DB reset complete." -ForegroundColor Green
