# Start AgentSym demo stack (Windows PowerShell)
# Usage: .\scripts\start-demo.ps1

$Root = Split-Path $PSScriptRoot -Parent
$Backend = Join-Path $Root "backend"
$Agent = Join-Path $Root "agent_provider_demo"
$Frontend = Join-Path $Root "frontend"

Write-Host "Starting AgentSym demo..." -ForegroundColor Cyan
Write-Host "  Backend:  http://127.0.0.1:8000"
Write-Host "  Agent:    http://127.0.0.1:9000"
Write-Host "  Frontend: http://127.0.0.1:5173"
Write-Host ""

Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$Backend'; .\.venv\Scripts\Activate.ps1; `$env:DEMO_AGENT_ENDPOINT='http://127.0.0.1:9000/agent/step'; uvicorn app:app --reload --port 8000"
)

Start-Sleep -Seconds 2

Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$Agent'; if (Test-Path .\.venv\Scripts\Activate.ps1) { .\.venv\Scripts\Activate.ps1 }; `$env:AGENT_HARNESS_MODE='crash_test'; uvicorn app:app --port 9000"
)

Start-Sleep -Seconds 2

Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$Frontend'; npm run dev -- --host 127.0.0.1"
)

Write-Host "Opened 3 terminals. Open http://127.0.0.1:5173 -> Agent Lab tab." -ForegroundColor Green
