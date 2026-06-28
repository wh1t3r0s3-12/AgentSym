# Start AgentSym demo stack (Windows PowerShell)
# Usage: .\scripts\start-demo.ps1 [-SkipAgent] [-Fresh]

param(
    [switch]$SkipAgent,
    [switch]$Fresh
)

$Root = Split-Path $PSScriptRoot -Parent
$Backend = Join-Path $Root "backend"
$Agent = Join-Path $Root "agent_provider_demo"
$Frontend = Join-Path $Root "frontend"

function Test-ServiceHealth {
    param(
        [string]$Url,
        [int]$TimeoutSec = 60
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 300) {
                return $true
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    return $false
}

Write-Host "Starting AgentSym demo..." -ForegroundColor Cyan
Write-Host "  Backend:  http://127.0.0.1:8000"
if (-not $SkipAgent) {
    Write-Host "  Agent:    http://127.0.0.1:9000"
} else {
    Write-Host "  Agent:    skipped (built-in scripted fallback)"
}
Write-Host "  Frontend: http://127.0.0.1:5173"
Write-Host ""

if ($Fresh) {
    Write-Host "Fresh requested: resetting and seeding demo DB..." -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot "reset-demo-db.ps1")
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Fresh reset failed (exit $LASTEXITCODE)." -ForegroundColor Red
        exit $LASTEXITCODE
    }
    Write-Host ""
}

Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$Backend'; .\.venv\Scripts\Activate.ps1; `$env:DEMO_AGENT_ENDPOINT='http://127.0.0.1:9000/agent/step'; uvicorn app:app --reload --port 8000"
)

Start-Sleep -Seconds 2

if (-not $SkipAgent) {
    Start-Process powershell -ArgumentList @(
        "-NoExit", "-Command",
        "cd '$Agent'; if (Test-Path .\.venv\Scripts\Activate.ps1) { .\.venv\Scripts\Activate.ps1 }; `$env:AGENT_HARNESS_MODE='crash_test'; uvicorn app:app --port 9000"
    )
    Start-Sleep -Seconds 2
}

Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$Frontend'; npm run dev -- --host 127.0.0.1"
)

Write-Host "Waiting for services..." -ForegroundColor Yellow

$backendOk = Test-ServiceHealth "http://127.0.0.1:8000/health"
$agentOk = $SkipAgent -or (Test-ServiceHealth "http://127.0.0.1:9000/health")
$frontendOk = Test-ServiceHealth "http://127.0.0.1:5173" 90

if (-not $backendOk) {
    Write-Host "Backend health check failed on :8000" -ForegroundColor Red
    exit 1
}
if (-not $SkipAgent -and -not $agentOk) {
    Write-Host "Agent health check failed on :9000 (built-in fallback still works)" -ForegroundColor Yellow
}
if (-not $frontendOk) {
    Write-Host "Frontend health check failed on :5173" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Demo ready: http://127.0.0.1:5173 -> Judge Demo tab" -ForegroundColor Green
Write-Host "Judge path: click 'Run full judge demo', then inspect Control Room and Policy Workbench." -ForegroundColor DarkGray
Write-Host "Optional: .\scripts\simulate-prod-event.ps1 to ingest another production incident" -ForegroundColor DarkGray
