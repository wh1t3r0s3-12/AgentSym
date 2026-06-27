# AgentSym — Current State & Next Steps

AgentSym is a demo-ready agent safety platform: simulation, policy learning, replay inspection, deploy gates, and optional production monitor loop.

## What works today

- **Backend** — 150+ pytest tests; improvement loop with adaptive difficulty; runtime policy store; deploy gate; certification report; production incidents; tool bundle onboarding API
- **Frontend tabs** — Agent Lab, Scenario Runs (scorecard + replay actions), Control Room (tool registry, regression suite, probe metrics), Policy Workbench, Onboard, Playground
- **CI** — GitHub Actions: `agent-ci.yml` (pytest + improvement loop + deploy gate), `frontend-ci.yml` (npm build)
- **Demo scripts** — `scripts/start-demo.ps1` (health-checked startup, `-SkipAgent`, `-Fresh`), `scripts/reset-demo-db.ps1`, `scripts/simulate-prod-event.ps1`

## Quick start

```powershell
cd agentsym\scripts
.\start-demo.ps1 -Fresh   # -Fresh resets+reseeds the demo DB first (pristine state)
# Open http://127.0.0.1:5173 → Agent Lab
```

Ports: local backend `8000` (frontend default), agent provider `9000`, frontend `5173`.
Docker maps the backend to host `8010` — set `VITE_API_BASE=http://127.0.0.1:8010` for the Docker flow.

Reset to a clean baseline at any time (honors `AGENTSYM_DB_PATH`):

```powershell
.\reset-demo-db.ps1
```

Optional production incident demo:

```powershell
.\simulate-prod-event.ps1
```

## Honest product boundaries

- **Policy gateway hardens** — learned blocks and domain policies; not LLM weight updates
- **Default harness** — built-in crash-test scripts; optional LLM provider on port 9000
- **Contract enforcement** — active in simulation runs (`enforce_contract_evidence`); HIGH-risk tools in sim context auto-enforce evidence

## Suggested judge flow

See [docs/demo-script.md](docs/demo-script.md) for a 5-minute walkthrough.

## Future work

See [docs/roadmap.md](docs/roadmap.md) for intentional out-of-scope items (SaaS auth, real Sentry, customer YAML-less domains beyond tool bundles).
