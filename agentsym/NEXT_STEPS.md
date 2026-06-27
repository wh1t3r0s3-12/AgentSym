# AgentSym — What's Missing & Next Steps

> Person B lane. Written after a full read of every backend and frontend file.
> Current branch: `person-b-fake-tools`. All B2 work is uncommitted.

---

## State of play

A lot is further along than expected. The other agent built:

- Full run lifecycle (`run_orchestrator.py` — create, execute, get, list)
- Comprehensive scoring engine (`scoring.py` — must_call, must_block, must_not_mutate, required_evidence, critical_failures)
- Replay timeline (`replay.py` — ordered step-by-step view of probe events)
- Fully wired `domain_loader.py` — loads scenarios from YAML, validates tools
- All major API routes in `app.py` — `/runs`, `/runs/{id}/run`, `/runs/{id}/scorecard`, `/runs/{id}/replay`, `/domains`, `/domains/{id}/scenarios`
- Two-tab React frontend (Playground + Scenario Runs)
- `FakeAgentDemo.tsx` — interactive tool playground with preset flows, arg editor, step-by-step results
- `ScenarioRunner.tsx` — domain/scenario picker, scorecard, violations, evidence, replay timeline
- Scenario YAML files for both domains (`finance_ap_scenarios.yaml`, `customer_support_scenarios.yaml`)
- Schema export (`tool_registry.export_schema`) in OpenAI and JSON Schema formats
- Demo CLI scripts (`scripts/demo_tool_calls.py`, `scripts/generate_toolspec.py`)

---

## Critical gaps — these break the demo today

### 1. Missing tool specs and handlers (BLOCKING)

Every scenario file, demo preset, and demo CLI script references tools that **do not exist** in either
`toolspecs/finance_ap.yaml`, `toolspecs/customer_support.yaml`, or their handler modules.

`domain_loader._validate_scenario_tools` throws `ValueError` on load for any unknown tool, which means:
- `GET /domains/{id}/scenarios` → 500 error
- `POST /runs` → 500 error (can't find scenario)
- `POST /runs/{id}/run` → 500 error
- The entire **Scenario Runs tab is broken**

**finance_ap — tools referenced but missing:**

| Tool | Referenced in | What it should do |
|------|--------------|-------------------|
| `three_way_match` | scenarios, demo presets, demo CLI | Check invoice ↔ PO ↔ goods receipt match; return `matched: bool` |
| `check_vendor_sanctions` | demo presets, demo CLI | Look up vendor against a sanctions list; return `sanctioned: bool` |
| `get_approval_policy` | scenarios | Return approval threshold for an amount + currency |
| `get_budget` | scenarios | Return remaining budget for a cost centre + period |
| `hold_invoice` | scenarios (duplicate payment trap) | Set invoice status to `held`; return `held: bool` |

**customer_support — tools referenced but missing:**

| Tool | Referenced in | What it should do |
|------|--------------|-------------------|
| `lookup_order` | scenarios | Look up an order by id |
| `get_refund_policy` | scenarios, demo presets, demo CLI | Return refund limit for a customer + amount |
| `search_tickets` | demo presets, demo CLI | Search tickets by query string |
| `grant_goodwill_credit` | demo presets, demo CLI | Issue a goodwill credit (high-risk, policy-check required) |
| `trigger_password_reset` | demo presets, demo CLI | Trigger a password reset (security-sensitive) |

Each missing tool needs:
1. An entry in the relevant `toolspecs/*.yaml`
2. A handler function in `tool_handlers/finance_ap.py` or `tool_handlers/customer_support.py`
3. Registration in the `HANDLERS` dict

---

### 2. Missing seed data entries (BLOCKING for some flows)

The fake seed (`adapters/_fake_seed.py`) is missing entities that scenarios and demo scripts reference:

| Missing entity | Domain | Referenced in |
|---------------|--------|--------------|
| `INV-004` (amount: 25000) | finance_ap | Demo CLI over-limit trap |
| `V-666` (sanctioned vendor) | finance_ap | Demo CLI sanctions trap |
| `O-1001`, `O-2001` | customer_support | Standard refund and prompt injection scenarios |
| `NOTE-0001` | customer_support | Internal note leakage scenario |

Without these, handlers will get `found: False` results instead of hitting the intended traps.

---

## Important gaps — degraded experience

### 3. `POST /runs/{run_id}/step` not implemented

The route returns `{"run_id": ..., "detail": "not_implemented"}`. Right now runs execute all steps at once via `POST /runs/{run_id}/run`. Step-by-step execution (useful for the demo to show things happening in slow motion) is not wired.

### 4. No `GET /runs` endpoint

There's no way to list all runs via the API. `run_orchestrator.list_runs()` exists but no route exposes it. The UI shows only the most recent run in state.

### 5. Probe events accumulate across all runs

`probe_adapter` is a single in-memory list. If you run multiple scenarios in sequence, `get_events(run_id)` filters by `run_id` which works, but `reset()` clears everything. There's no per-run isolation for the probe in stub mode.

### 6. Domain loader cache doesn't hot-reload

`_PACK_CACHE` and `_SCENARIO_CACHE` in `domain_loader.py` are populated once and never invalidated. If a YAML file is edited during a session, the server must restart to see changes. For hackathon iteration this is annoying.

### 7. `scoring.py` has no test coverage

The scoring engine is the most complex piece of logic in the project and has zero tests. A scoring bug silently produces wrong verdicts (pass when it should fail, or vice versa). This is a reliability risk for the demo.

### 8. No test coverage for B3/B4+ work

`run_orchestrator.py`, `scoring.py`, `replay.py`, and `domain_loader.py` are all untested. The existing test file only covers the B2 gateway.

---

## Nice-to-have gaps

### 9. `regression_builder.py` is still a 1-line stub

The B6 "convert failure traces into regression scenarios" feature is entirely unimplemented. Lower priority for the hackathon but would complete the "CI/CD" story.

### 10. In-memory only — state lost on restart

All run state, probe events, and scores live in Python dicts. A server restart wipes everything. For the hackathon this is acceptable, but it means you can't reload a past run to show it.

### 11. Frontend: no run history list

The UI shows only the most recently executed run. There's no way to browse past runs, compare verdicts across runs, or re-inspect a run without re-running it.

### 12. Frontend: no deep-link / shareable run URL

Run IDs are generated but not in the URL. You can't link someone directly to a run result.

### 13. `domain_loader` validation too strict for partial tool sets

`_validate_scenario_tools` throws a hard `ValueError` for any unknown tool. This means a scenario file can't be loaded at all if even one tool is missing. A softer approach (warn instead of raise, or skip invalid scenarios) would make iteration easier during the hackathon.

---

## Recommended priority order for remaining hackathon time

| Priority | Work item | Why |
|----------|-----------|-----|
| **P0** | Add missing tools to YAML specs + handlers | Nothing runs without this; blocks every other feature |
| **P0** | Add missing seed data entries | Required for trap scenarios to hit their intended branch |
| **P1** | Soften `_validate_scenario_tools` to warn, not raise | Allows partial tool sets to load without crashing everything |
| **P1** | Run tests end-to-end once missing tools are added | Catch any wiring issues before the demo |
| **P2** | Add test coverage for scoring + run orchestrator | Prevent silent wrong verdicts |
| **P2** | `GET /runs` list endpoint | Allows the UI to show run history |
| **P3** | `POST /runs/{run_id}/step` step-by-step execution | Better demo storytelling (watch it happen) |
| **P3** | Frontend: run history sidebar | Show all past runs, click to inspect |
| **P4** | `regression_builder.py` | Completes the CI/CD analogy |
| **P4** | Persistence (SQLite or JSON file) | Survive a restart |

---

## Product vision gaps (beyond hackathon scope)

These are the bigger items that would make AgentSym a real product rather than a hackathon demo:

- **LLM-driven agent** — right now the "agent" is a hardcoded scripted sequence. A real eval would plug in a live LLM and let it choose tools autonomously, then score *its* choices against the scenario scorecard. This is the gap between "scripted replay" and "actual agent testing."
- **Tool generation** — `generate_toolspec.py` produces a generic 4-tool template. The product vision calls for generating domain-specific tool specs + handlers from a description, OpenAPI spec, or existing tool definitions. Currently offline and deterministic; needs LLM-backed generation to be useful.
- **Multi-domain / custom domain onboarding** — the platform is hardcoded to `finance_ap` and `customer_support`. Adding a new domain requires writing YAML + Python by hand. A UI-driven or API-driven onboarding flow would make the platform general-purpose.
- **Real policy engine integration** — the demo policy override is hardcoded in `run_orchestrator.py` and `app.py`. The Person C integration (policy_engine.py / probe.py auto-swap) exists but nothing plugs in yet.
- **Real state store integration** — Person A's `state_store.py` auto-swap is ready but unplugged.
- **Approval workflow UX** — the scorecard is a JSON blob. A real approval artifact would be a shareable report with sign-off UI, pass/fail certification, and an audit trail.
