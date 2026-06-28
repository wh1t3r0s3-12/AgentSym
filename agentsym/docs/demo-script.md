# AgentSym judge demo script

## Start

```powershell
cd agentsym\scripts
.\start-demo.ps1 -Fresh
```

Wait for: `Demo ready: http://127.0.0.1:5173 -> Judge Demo tab`

## 0:00-0:45 - Open with the product

Open **Judge Demo**. Say:

> AgentSym is trust infrastructure for agents. It proves an agent will do what
> you expect before prod, then keeps watching after release. The loop is:
> explicit expectations, simulation evidence, release gates, production replay,
> and regressions that prevent the same failure from shipping twice.

Point at **Real-world engines**:

- ERP payments engine
- Support desk engine
- Browser/computer-use engine
- Filesystem/workflow engine

This proves the demo is not only finance or support; those are sample sectors.

Point at **Trust proof**:

- Expected behavior is explicit
- Behavior is tested before prod
- Release decisions have reasons
- Production failures become prevention

## 0:45-2:30 - Run the full loop

Click **Run full judge demo**.

Narrate while it runs:

1. AgentSym registers a release candidate build.
2. It evaluates the deploy gate before hardening.
3. It runs realistic simulations with a bad/risky agent.
4. It generates regressions and policy suggestions.
5. It ingests a production-style incident.
6. It creates replay, regression, and policy artifacts.

When it finishes, show:

- Before gate
- After gate
- Final gate
- Learned policy count
- Timeline of generated artifacts

## 2:30-3:30 - Production monitoring and incident lifecycle

Click **Inspect incidents and gate**.

In **Control Room**:

1. Open incident **Replay**.
2. Show redacted args, missing requirements, forbidden effects, and recovery actions.
3. Use **Investigate**, then **Resolve**, then **Reopen** if asked.
4. Point out that repeated/resolved incidents can become `regressed` or `escalating`.

## 3:30-4:30 - Policy review

Click **Review generated policies** or open **Policy Workbench**.

Show:

- Pending/applied/dismissed filter
- Proposed condition JSON
- Existing matching policies
- Apply/Dismiss decision buttons

Say:

> AgentSym improves the policy, contract, scenario, and regression layer around
> the agent. It can suggest prompt/tool changes, but the core loop is safer
> release control.

## 4:30-5:00 - Replay and certification

Optional drilldowns:

- **Open simulation runs** to inspect scorecards, trace waterfall, and counterfactuals.
- **Download certification** in Control Room to show the release report.

Closing line:

> AgentSym closes the loop: simulate, gate, monitor, replay, and prevent the same
> failure from shipping twice.
