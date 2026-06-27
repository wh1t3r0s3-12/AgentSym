# AgentSym — 5-minute judge demo script

## Before you start

```powershell
cd agentsym\scripts
.\start-demo.ps1
```

Wait for: `Demo ready: http://127.0.0.1:5173`

## Minute 0–1: Agent Lab

1. Open **Agent Lab** tab (default).
2. Confirm backend readiness (green); agent optional (built-in fallback OK).
3. Keep **Standard** preset; click **Run bad agent → auto-improve**.
4. Narrate: *"Bad agent proposes risky tools on purpose; the policy gateway hardens each round — not LLM retraining."*

## Minute 1–2: Loop trace

1. When results appear, expand **Loop trace** round 2+.
2. Point at **Policy document** entries (trap tools + variant blocks).
3. Click **Replay** on a failure sample → lands in **Scenario Runs** with job/run deep link.

## Minute 2–3: Scenario Runs inspection

1. On selected run, show **Scorecard** chips (must_block, contract checks).
2. On a blocked step, click **What if allowed?** for counterfactual damage report.
3. On a failed run, **Create regression** / **Create policy suggestion**.

## Minute 3–4: Control Room

1. Open **Control Room**; register or load build id from lab.
2. **Run Gate** — show suite pass, contract coverage, decision.
3. Skim **Tool registry**, **Regression suite**, **Probe metrics** panels.
4. **Download certification** JSON.

## Minute 4–5: Production loop (optional)

```powershell
.\simulate-prod-event.ps1
```

1. Refresh Control Room **Incidents** → create regression.
2. Open **Policy Workbench** tab → pending suggestions / apply.

## Closing line

*"AgentSym closes the loop: simulate → learn policies → gate deploy → capture production incidents as regressions for the next build."*
