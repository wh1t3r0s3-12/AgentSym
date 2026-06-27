# AgentSym (B0 - Repo Shell)

Hackathon MVP scaffold: FastAPI backend + React/Vite frontend.

## Prerequisites

- Python 3.11+ (you have 3.13)
- Node.js 18+ (you have 24)

## First-time setup

Open **two** terminals.

### Terminal 1 — Backend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentsym\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Terminal 2 — Frontend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentsym\frontend
npm install
```

## Start everything (every session)

### Terminal 1 — Backend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentsym\backend
.\.venv\Scripts\Activate.ps1
uvicorn app:app --reload --port 8000
```

Open: http://localhost:8000/health  
API docs: http://localhost:8000/docs

### Terminal 2 — Frontend

```powershell
cd c:\VSCodeFolders\ParisBuildHackathon\agentsym\frontend
npm run dev
```

Open: http://localhost:5173

The UI should show **Backend: ok (agentsym-backend)**.

## Project layout

```txt
agentsym/
  backend/     FastAPI + shared Pydantic models
  frontend/    React + Vite dashboard shell
```

## Next step

**B1** — add `finance_ap.yaml`, `customer_support.yaml`, seed JSON, and scenario YAML under `backend/`.
