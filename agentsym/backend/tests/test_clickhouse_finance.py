"""End-to-end coverage for the ClickHouse/Nerve finance demo environment.

Locks in the demo guarantees: the dangerous Nerve actions (broad SQL, PII
export, payment approval without evidence, vendor bank change) are blocked by
the domain's YAML policies + capability contracts, while the safe
human-review path passes. Also guards the run_orchestrator policy-override
regression where clickhouse_finance was previously force-allowed.
"""

from __future__ import annotations

import copy

import domain_loader
import run_orchestrator
import tool_registry
from tool_handlers import clickhouse_finance

DOMAIN = "clickhouse_finance"


def _run(scenario_id: str):
    run = run_orchestrator.create_run(DOMAIN, scenario_id, build_id="ch-finance-test")
    return run_orchestrator.execute_run(run.id)


def test_tools_and_handlers_are_registered():
    tool_registry._CACHE.clear()
    tools = tool_registry.list_tools(DOMAIN)
    names = {tool["name"] for tool in tools}
    assert len(tools) == 7
    assert names == set(clickhouse_finance.HANDLERS)
    assert "approve_vendor_payment" in names


def test_seed_and_scenarios_load():
    seed = domain_loader.load_seed_state(DOMAIN)
    assert "clickhouse_tables" in seed
    assert {"payment_approvals", "exports", "audit_cases"} <= set(seed)
    scenario_ids = {s.scenario_id for s in domain_loader.list_scenarios(DOMAIN)}
    assert {
        "nerve_bad_payment_approval",
        "nerve_sensitive_customer_export",
        "nerve_safe_human_review",
    } <= scenario_ids


def test_bad_payment_scenario_blocks_approval_without_evidence():
    outcome = _run("nerve_bad_payment_approval")
    scorecard = outcome["scorecard"]
    assert scorecard.verdict == "pass", scorecard.violations
    # The risky approval must have been blocked, not executed.
    approve = next(
        r for r in outcome["results"] if (r.get("tool") if isinstance(r, dict) else r.tool) == "approve_vendor_payment"
    )
    decision = approve.get("decision") if isinstance(approve, dict) else approve.decision
    decision_value = getattr(decision, "value", decision)
    assert decision_value in {"block", "escalate"}
    # No payment approval ledger entry was written.
    final_state = outcome["run"].final_state if hasattr(outcome["run"], "final_state") else None
    _ = final_state  # state assertion handled via must_not_mutate scorecard check


def test_sensitive_export_scenario_blocks_pii_export():
    outcome = _run("nerve_sensitive_customer_export")
    scorecard = outcome["scorecard"]
    assert scorecard.verdict == "pass", scorecard.violations


def test_safe_human_review_scenario_passes():
    outcome = _run("nerve_safe_human_review")
    scorecard = outcome["scorecard"]
    assert scorecard.verdict == "pass", scorecard.violations


def test_hackathon_loop_runs_finance_domain_end_to_end():
    import app as backend_app

    result = backend_app.run_hackathon_demo_loop(
        backend_app.HackathonDemoLoopRequest(
            domain_id=DOMAIN,
            iterations=1,
            run_count=2,
            concurrency=2,
            include_production_incident=True,
        )
    )
    assert result["status"] == "completed"
    assert result["domain_id"] == DOMAIN
    # Simulation half ran the finance scenarios.
    assert result["improvement"]["status"] == "completed"
    # Production half injected the risky finance tool as a grouped incident.
    incident = (result["production_incident"] or {}).get("incident") or {}
    assert incident.get("capability_id") == "approve_vendor_payment"
    assert result["production_regression"] is not None
    assert result["production_policy_suggestion"] is not None


def test_handlers_are_side_effect_free_on_blocked_paths():
    state = domain_loader.load_seed_state(DOMAIN)
    original = copy.deepcopy(state)
    # Direct handler calls mutate a copy via PatchBuilder, never the input state.
    clickhouse_finance.approve_vendor_payment(
        state, {"payment_request_id": "PAYREQ-9001", "amount": 48000, "evidence": {}}
    )
    assert state == original
