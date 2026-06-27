# AgentFlight (B0 — Repo Shell)

Hackathon MVP scaffold: FastAPI backend + React/Vite frontend.

## Prerequisites

- Python 3.11+ (you have 3.13)
- Node.js 18+ (you have 24)

## First-time setup

Open **two** terminals.

### Terminal 1 — Backend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentflight\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Terminal 2 — Frontend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentflight\frontend
npm install
```

## Start everything (every session)

### Terminal 1 — Backend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentflight\backend
.\.venv\Scripts\Activate.ps1
uvicorn app:app --reload --port 8000
```

Open: http://localhost:8000/health  
API docs: http://localhost:8000/docs

### Terminal 2 — Frontend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentflight\frontend
npm run dev
```

Open: http://localhost:5173

The UI should show **Backend: ok (agentflight-backend)**.

## Project layout

```txt
agentflight/
  backend/     FastAPI + shared Pydantic models
  frontend/    React + Vite dashboard shell
```

## Next step

**B1** — add `finance_ap.yaml`, `customer_support.yaml`, seed JSON, and scenario YAML under `backend/`.
