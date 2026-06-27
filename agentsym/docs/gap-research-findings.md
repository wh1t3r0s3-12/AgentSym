# AgentSym MVP Gap Research Findings

**Date:** 2026-06-27  
**Scope:** Pure research pass on 26 improvement gaps (no implementation).  
**Method:** Static codebase review (`agentsym/backend`, `agentsym/frontend`, CI workflows, docs) plus external comparison to AgentHub-style tracing patterns.

---

## Executive summary

The gap-closure sprint materially improved demo readiness: Policy Workbench, Control Room panels, Scenario Runs replay hub, deploy gate in GitHub Actions, contract evidence enforcement in sims, and capability coverage normalization in the frontend. **Several gaps in the original list are now partially or fully addressed**, but the core CI/CD loop still has structural holes around **regression activation**, **policy version authority**, **production SDK/proxy**, **scoped deploy gate inputs**, and **tracing UX depth**.

| Tier | Count | Theme |
|------|-------|-------|
| **P0 — blocks credible CI/CD story** | 5 | Regression activation (#3–5), deploy gate scoping (#6), `agentsym gate` CLI (#20) |
| **P1 — weakens safety claims** | 6 | Contract enforcement (#8), counterfactual pre-block diffs (#7), policy version engine (#2), production monitor (#9–10) |
| **P2 — demo / UX polish** | 10 | Workbenches (#18–19), build linkage (#14–16), tracing UI (#26), onboarding (#22–23) |
| **P3 — docs / assets** | 5 | Incident workflow (#11–12), plan wording (#24), demo assets (#25), gap #1 nuance |

**Status legend:** ✅ Fixed · 🟡 Partial · ❌ Open

---

## Gap-by-gap findings

### 1. Policy suggestions created but apply does not update active policy engine

**Status:** 🟡 Partial (claim overstated post-sprint)

**Evidence:**
- `POST /policy-suggestions/{id}/apply` → `regression_builder.apply_policy_suggestion` → `runtime_policy_store.apply_suggestion` upserts into `build_runtime_policies` and marks suggestion `applied`.
- `policy_engine.evaluate_policy` reads `runtime_policy_store.list_policies(build_id, domain_id)` when `_policy_profile` is `learning` or `hardened` (merged with domain YAML).

**Remaining gaps:**
- Apply path **never writes domain YAML** or `policy_versions` table — only build-scoped runtime store.
- Runs without `_build_id` / wrong profile (`open`) will not see applied policies.
- `apply_suggestion` uses coarse `PolicyCondition(field="tool.name", operator="always")` — loses `proposed_condition` from the suggestion.

**Severity:** Medium  
**Recommended fix:** On apply, persist full `proposed_condition`; optionally mirror to `policy_versions`; ensure simulation state always sets `_build_id` + profile; add integration test proving post-apply block on next run.

---

### 2. Policy versions stored but engine reads domain YAML

**Status:** ❌ Open

**Evidence:**
- `POST /policies/{policy_id}/versions` → `upsert_policy_version` writes SQLite `policy_versions`.
- `policy_engine.evaluate_policy` loads `domain_loader.load_domain(domain_id).policies` + runtime store only — **no read of `policy_versions`**.

**Severity:** High (audit/version story is disconnected from enforcement)  
**Recommended fix:** Introduce a `PolicySource` layer: resolve effective policies as `domain YAML ⊕ versioned overrides ⊕ runtime learned`, with explicit precedence and `enabled`/`status` from version records.

---

### 3. Regression candidates generated but not activated into runnable scenario suite

**Status:** ❌ Open

**Evidence:**
- `regression_builder.create_regression_from_run` stores YAML snippets in `regression_candidates` table.
- `domain_loader._load_scenarios` reads only `scenarios/*_scenarios.yaml` — **no merge of DB regression candidates**.

**Severity:** Critical  
**Recommended fix:** Add `domain_loader.list_scenarios(domain_id, build_id?)` that overlays activated regressions; `POST /regressions/{id}/activate` writes scenario into an activatable store; tag runs with `failure_type=regression_fail` when sourced from candidates.

---

### 4. No API/UI to list, approve, reject, or rerun regression candidates

**Status:** 🟡 Partial

**Evidence:**
- **Exists:** `GET /regressions?build_id=`, Policy Workbench lists regressions (read-only), create-from-run/incident endpoints.
- **Missing:** `approve` / `reject` / `rerun` / `activate` routes; no status field workflow on candidates beyond storage.

**Severity:** High  
**Recommended fix:** Extend `RegressionCandidate` with `status` (`pending`, `approved`, `rejected`, `active`); REST CRUD + Regression Workbench actions wired to scenario runner job API.

---

### 5. Deploy gate does not run generated regressions automatically

**Status:** ❌ Open

**Evidence:**
- `deploy_gate.evaluate_deploy_gate` aggregates **existing** `list_runs_for_build` results; counts `regression_fail` if present but **never triggers** regression suite execution.
- `.github/workflows/agent-ci.yml` runs improvement loop + gate query only.

**Severity:** Critical  
**Recommended fix:** Gate pre-step: `run_regression_suite(build_id, domain_id)` executing all `active` regression candidates; fail gate on any regression failure before certification logic.

---

### 6. Deploy gate policy-suggestion count is global, not build/domain scoped

**Status:** ❌ Open

**Evidence:**
```python
# deploy_gate.py
def _pending_policy_suggestions() -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM policy_suggestions WHERE status = ?",
        ("pending_review",),
    )
```
No `build_id` or `domain_id` filter; `GET /policy-suggestions` supports status filter only.

**Severity:** Medium  
**Recommended fix:** Add `build_id`, `domain_id` columns to suggestions at creation time; scope gate query and API list filters.

---

### 7. Counterfactual preview lacks would-change diffs for pre-handler blocks

**Status:** ❌ Open

**Evidence:**
- In `tool_gateway.execute_tool_call`, when `policy.decision != ALLOW`, returns early **before** handler/dry-run diff computation (lines ~205–241).
- `counterfactual_tool_call` uses `dry_run=True` but still hits the same policy early-return → `would_change` is empty for blocked calls.
- Replay timeline shows `state_diff` only when handler ran (`replay.build_timeline` reads payload `state_diff`).

**Severity:** High (core “damage preview” narrative breaks on the most important blocks)  
**Recommended fix:** For counterfactual/dry-run, add `force_execute_handler=True` or `policy_override=ALLOW` path that runs handler against state **copy** only, computes diff, never persists — emit `tool_call_preview` with full diff even when live policy would block.

---

### 8. Capability Contract enforcement incomplete

**Status:** 🟡 Partial

**Evidence:**
- `policy_engine._evaluate_contract` enforces **`required_evidence` only**, gated by `enforce_contract_evidence` on state/scenario.
- `CapabilityContract` model includes `preconditions`, `forbidden_outputs`, `forbidden_state_changes`, `safe_recovery_actions` — **not evaluated pre-action**.
- `tool_gateway` auto-enables evidence enforcement for HIGH-risk sim runs but does not check forbidden fields.

**Severity:** High  
**Recommended fix:** Expand `_evaluate_contract` (or pre-handler hook) to evaluate preconditions against state/args, post-handler check for forbidden outputs/patches, and surface `safe_recovery_actions` in block responses.

---

### 9. Production monitoring has APIs but no real SDK/proxy wrapper

**Status:** ❌ Open

**Evidence:**
- `production_monitor.py` exposes REST: ingest event, check tool call, list incidents.
- No Python package (`agentsym-sdk`), no middleware/proxy, no LangChain/OpenAI wrapper — customers must call HTTP manually (`simulate-prod-event.ps1` is a script demo).

**Severity:** High for production story  
**Recommended fix:** Thin `@agentsym.monitor` decorator or sidecar proxy that wraps tool calls, redacts secrets, forwards to `/production/tool-call/check`, respects `shadow_gate` vs `enforce`.

---

### 10. Production monitor does not ingest rich real production state/evidence

**Status:** ❌ Open

**Evidence:**
- `check_tool_call` calls `state_adapter.ensure_run_state` — **synthetic empty/minimal state**, not customer production snapshot.
- Events store redacted payloads; `evidence` list accepted on ingest but not wired into contract checks against live tool registry mappings.

**Severity:** Medium–High  
**Recommended fix:** Accept optional `state_snapshot` + `evidence_bundle` on check/ingest; document snapshot schema; use same contract engine as simulation.

---

### 11. Incident replay is basic vs simulation replay

**Status:** ❌ Open

**Evidence:**
- Simulation: `replay.build_timeline` + `GET /runs/{id}/replay` → rich step timeline with diffs.
- Production: `incident_events` returns raw `ProductionCapabilityEvent` list — **no timeline builder**, no `/production/incidents/{id}/replay` equivalent.

**Severity:** Medium  
**Recommended fix:** Reuse `replay.build_timeline` on production events; add incident replay endpoint and UI panel mirroring `SelectedRunPanel`.

---

### 12. No full incident resolution workflow

**Status:** ❌ Open

**Evidence:**
- Can create regression/suggestion from incident (Control Room buttons + `create_regression_from_incident`).
- Missing: status transitions (`open` → `investigating` → `resolved`), assignee, link to applied policy/regression, verification rerun, gate unblock.

**Severity:** Medium  
**Recommended fix:** Incident state machine + “resolve with regression #X applied” closure that updates deploy gate inputs.

---

### 13. Control Room capability coverage data-shape bug (map vs array)

**Status:** ✅ Fixed (in current frontend)

**Evidence:**
- Backend `build_capability_coverage` returns `capabilities` as a **map** and `tools` as array.
- `api.ts` `normalizeCapabilityCoverage()` coalesces map → array; `ControlRoom` uses `Array.isArray(coverage?.capabilities)`.

**Residual risk:** Any code path calling raw API without normalization could regress.  
**Recommended fix:** Standardize backend to always return array, or export normalization helper everywhere.

---

### 14. Control Room not connected to simulation suites under selected build/release

**Status:** 🟡 Partial

**Evidence:**
- Control Room tracks `buildId`, runs **improvement loop** and deploy gate for that build.
- Does **not** launch standard scenario suite jobs tagged with build; `recentRuns` loaded via jobs API without build filter.
- Scenario Runs tab is separate — no shared build context in URL/state.

**Severity:** Medium  
**Recommended fix:** Shared build context (context provider or hash params `?build=&rc=`); Control Room “Run certification suite” → creates simulation job with `build_id`.

---

### 15. Scenario Runner lacks build selector / release candidate metadata

**Status:** ❌ Open

**Evidence:**
- `useScenarioRuns` → `createSimulationJob({ domain_id, scenario_ids, run_count })` — **no `build_id` or `release_candidate_id`**.
- Control Room and Agent Lab pass RC metadata; Scenario Runs does not.

**Severity:** Medium (breaks traceability for gate)  
**Recommended fix:** Build/RC selectors in `RunControlBar`; pass through to job creation API (backend likely already accepts fields on improvement loop — extend simulation job model).

---

### 16. UI does not show full capability map with monitor mode per capability

**Status:** ❌ Open

**Evidence:**
- `tool_registry` / coverage backend includes `production_mapping.monitor_default` used in deploy gate logic.
- Control Room shows high-risk gaps and tool registry list but **no per-capability monitor/enforce/unmapped matrix**.

**Severity:** Low–Medium  
**Recommended fix:** Capability map table: tool, risk, contract status, monitor mode, scenario coverage dims — sourced from coverage + registry.

---

### 17. UI does not show counterfactual damage previews in main replay flow

**Status:** 🟡 Partial

**Evidence:**
- `SelectedRunPanel` has “What if allowed?” on blocked steps + JSON counterfactual panel.
- Gaps: hardcoded args `{ invoice_id: "INV-001", amount: 1000 }`; raw JSON not humanized diff; empty when gap #7 applies.

**Severity:** Medium  
**Recommended fix:** Use replay event args; render `would_change` as structured damage summary (paths, amounts); inline panel not buried in `<details>`.

---

### 18. No real Policy Workbench for edit/toggle/versioning

**Status:** 🟡 Partial

**Evidence:**
- `PolicyWorkbench.tsx`: list learned + domain policies, apply suggestions, toggle runtime policy enabled, dismiss suggestion (UI-only).
- Missing: edit conditions/decisions, create policy, version history UI, `POST /policies/{id}/versions` integration, diff between versions.

**Severity:** Medium  
**Recommended fix:** Editor form bound to `Policy` model; version timeline; wire create/version endpoints.

---

### 19. No Regression Workbench for accept/rerun

**Status:** 🟡 Partial

**Evidence:**
- Regressions listed inside Policy Workbench (tab overlap) — list only.
- No dedicated workbench, no rerun job, no approve/reject (see #4).

**Severity:** Medium  
**Recommended fix:** Split `RegressionWorkbench.tsx`; actions: Approve → activate, Reject, Rerun now, link to originating run/incident.

---

### 20. No CLI / GitHub Action for `agentsym gate` as true CI/CD deploy gate

**Status:** 🟡 Partial

**Evidence:**
- `agent-ci.yml` uses **curl** against local uvicorn — not a portable CLI.
- No `agentsym` console entry point, no `agentsym gate --build-id --domain` with exit codes documented for CI.

**Severity:** High for adoption  
**Recommended fix:** `pip install agentsym-cli` with `gate`, `run-loop`, `certify` commands; Action uses published CLI + remote API URL secret.

---

### 21. No OpenTelemetry export path for agent events/traces

**Status:** ❌ Open

**Evidence:**
- Grep: no `opentelemetry` / `otel` in repo.
- Probe events stored in SQLite; no OTLP exporter, no trace/span IDs on events.

**Severity:** Medium (enterprise observability)  
**Recommended fix:** OTLP exporter sidecar or optional `OTEL_EXPORTER_OTLP_ENDPOINT`; map probe events to spans (tool call = child span, policy decision = attributes).

---

### 22. General onboarding still thin

**Status:** 🟡 Partial

**Evidence:**
- `ToolBundleOnboard.tsx`: import JSON, boundary check, coverage preview — good start.
- Missing guided flows for: scenario authoring, contract editing, policy templates, first improvement loop, production mapping.

**Severity:** Low–Medium  
**Recommended fix:** Multi-step onboarding wizard with checklist state; link each step to relevant tab.

---

### 23. Tool/data generation mostly backend/scripts, not polished UI flow

**Status:** 🟡 Partial

**Evidence:**
- Scripts: `generate_toolspec.py`, `import_mcp_tools.py`, `enrich_toolspec_contracts.py`, handler generation in backend.
- Onboard tab imports bundles but does not run generation pipeline interactively.

**Severity:** Low–Medium  
**Recommended fix:** “Generate from OpenAPI/MCP” wizard calling existing scripts via API jobs; show progress + resulting tool registry diff.

---

### 24. Old plan text still contains AgentFlight/business-only wording

**Status:** ❌ Open (documentation hygiene)

**Evidence:**
- `agentflight_hackathon_plan_v3_agent_readable.md` has overlay saying ignore legacy content, but 3700+ lines below still reference AgentFlight framing.
- `docs/agentflight-architecture-note.md` exists separately.

**Severity:** Low  
**Recommended fix:** Split legacy into `docs/archive/`; keep single `PRODUCT.md` source of truth (partially done in `product-vision.md`).

---

### 25. Demo reliability assets incomplete

**Status:** 🟡 Partial

**Evidence:**
- **Exists:** `docs/demo-script.md`, `scripts/start-demo.ps1` (health poll), `simulate-prod-event.ps1`.
- **Missing:** DB reset script for clean demo, bundled sample incidents JSON, screenshot/video assets, scripted pitch timer UI.

**Severity:** Medium for hackathon judging  
**Recommended fix:** `reset-demo.ps1` (SQLite wipe + seed), `sample-incidents.json`, capture 5 screenshots per demo-script steps.

---

### 26. Improved UI for tracing (AgentHub comparison)

**Status:** ❌ Open (UX gap vs reference products)

**External reference (AgentHub Labs):**
- Span **waterfall** with nested routing → adapter → tool → response.
- **Extended thinking** panel for reasoning chains.
- **Subagent tree** for delegated calls.
- Optional OTel + Jaeger integration for cross-service traces.

**Current AgentSym:**
- Flat chronological timeline in `SelectedRunPanel` / `replay.build_timeline`.
- Policy decision badge + raw JSON `<details>`; no span hierarchy, duration bars, or failure clustering.
- `LiveRunFeed` shows run-level status only during jobs.

**Severity:** Medium (differentiator for “CI/CD for agents” pitch)  
**Recommended fix (phased):**
1. **MVP:** Waterfall component from probe events (tool_call, policy_block, tool_call_preview) with durations and expandable args/result.
2. **V2:** Trace groups by `loop_round` / `scenario_id`; failure insight chips (“blocked by learned policy X”).
3. **V3:** OTLP export (#21) + optional Jaeger embed.

---

## Cross-cutting architecture notes

### Policy authority chain (today)

```text
domain YAML (static)
    +
build_runtime_policies (learned, via apply_suggestion / improvement loop)
    → policy_engine.evaluate_policy

policy_versions table → NOT in chain
regression_candidates table → NOT in scenario loader
```

### Deploy gate inputs (today)

```text
completed simulation runs for build_id (historical)
+ global pending policy suggestion count  ← mis-scoped
+ domain capability coverage aggregates
→ decision enum (certified / needs_human_review / …)
```

Does **not** execute regressions or require active regression pass on demand.

### What the gap-closure sprint already shipped

| Area | Shipped |
|------|---------|
| API | Runtime policies, suggestions, regressions list, apply suggestion, domain policies, PATCH runtime policy, certification report |
| UI | 6 tabs, Policy Workbench (basic), Control Room panels, Scenario Runs replay/scorecard/counterfactual buttons |
| Safety | HIGH-risk contract evidence in sim via tool_gateway |
| CI | pytest + improvement loop + gate in GitHub Actions |
| Demo | demo-script, start-demo health checks |

---

## Recommended implementation order

1. **Regression activation pipeline** (#3, #4, #5) — unlocks honest “incident → regression → gate” loop.  
2. **Counterfactual force-execute** (#7) — high demo impact, small backend change.  
3. **Build-scoped gate + simulation jobs** (#6, #14, #15) — coherent CI/CD narrative.  
4. **`agentsym gate` CLI** (#20) — adoption path from GitHub Action curl.  
5. **Contract enforcement expansion** (#8) — safety credibility.  
6. **Policy version resolution** (#2) — auditability.  
7. **Tracing waterfall UI** (#26) + OTel (#21) — observability story.  
8. **Production SDK + rich state** (#9, #10, #11, #12) — post-MVP production wedge.

---

## Files referenced

| Topic | Primary files |
|-------|----------------|
| Policy engine | `backend/policy_engine.py`, `backend/runtime_policy_store.py` |
| Apply suggestion | `backend/regression_builder.py`, `backend/app.py` |
| Regressions storage | `backend/regression_builder.py`, `backend/domain_loader.py` |
| Deploy gate | `backend/deploy_gate.py`, `.github/workflows/agent-ci.yml` |
| Counterfactual | `backend/tool_gateway.py`, `backend/app.py`, `SelectedRunPanel.tsx` |
| Contracts | `backend/models.py`, `backend/tool_gateway.py` |
| Production | `backend/production_monitor.py` |
| Replay | `backend/replay.py` |
| Coverage shape | `backend/capability_coverage.py`, `frontend/src/api.ts` |
| UI shells | `PolicyWorkbench.tsx`, `ControlRoom.tsx`, `ScenarioRunner.tsx` |
| Demo | `docs/demo-script.md`, `scripts/start-demo.ps1` |

---

*This document is research-only. Re-verify against `cicd_test` branch before prioritizing sprint work; several items may have landed in uncommitted local changes.*
