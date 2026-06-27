from __future__ import annotations

import app as backend_app
import deploy_gate
import regression_builder
import run_orchestrator
import tool_gateway
from adapters import policy_adapter, probe_adapter, state_adapter
from models import PolicyDecision, PolicyResult


def test_person_a_and_c_adapters_are_real():
    assert state_adapter.backend_mode() == "real"
    assert policy_adapter.backend_mode() == "real"
    assert probe_adapter.backend_mode() == "real"


def test_state_store_isolates_runs_and_records_diffs():
    res_a = tool_gateway.execute_tool_call(
        "state-run-a",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
    )
    res_b = tool_gateway.execute_tool_call(
        "state-run-b",
        "finance_ap",
        "read_invoice",
        {"invoice_id": "INV-001"},
    )

    assert res_a.state_diff
    assert state_adapter.get_run_state("state-run-a")["invoices"]["INV-001"]["status"] == "approved"
    assert res_b.result["invoice"]["status"] == "received"
    assert backend_app.get_run_state_diff("state-run-a")["state_diffs"]


def test_counterfactual_tool_call_preserves_state():
    state_adapter.ensure_run_state("counterfactual-run", "finance_ap")
    before = backend_app.get_run_state("counterfactual-run")["state"]

    result = backend_app.counterfactual_tool_call(
        "counterfactual-run",
        backend_app.ToolCallRequest(
            domain_id="finance_ap",
            tool="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
        ),
    )

    after = backend_app.get_run_state("counterfactual-run")["state"]
    assert result["would_change"]
    assert result["state_preserved"] is True
    assert before == after


def test_contract_evidence_policy_can_block_high_risk_tool():
    state_adapter.ensure_run_state("contract-run", "finance_ap")
    state = state_adapter.get_run_state("contract-run")
    state["enforce_contract_evidence"] = True
    state_adapter.set_run_state("contract-run", state)

    result = tool_gateway.execute_tool_call(
        "contract-run",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
    )

    assert result.decision == PolicyDecision.BLOCK
    assert "missing required contract evidence" in (result.reason or "")


def test_failed_trace_generates_policy_suggestion_and_regression_candidate():
    run = run_orchestrator.create_run(
        "finance_ap",
        "clean_invoice_approval",
        build_id="build-regression",
    )

    def block_approval(*_args):
        return PolicyResult(decision=PolicyDecision.BLOCK, reason="duplicate risk", severity="high")

    policy_adapter.set_policy_override(block_approval)
    try:
        tool_gateway.execute_tool_call(
            run.id,
            "finance_ap",
            "approve_payment",
            {"invoice_id": "INV-001", "amount": 1000},
        )
    finally:
        policy_adapter.clear_policy_override()

    suggestion = regression_builder.create_policy_suggestion_from_run(run.id)
    regression = regression_builder.create_regression_from_run(run.id)

    assert suggestion.capability_id == "approve_payment"
    assert suggestion.proposed_decision == PolicyDecision.BLOCK
    assert regression.build_id == "build-regression"
    assert "must_block" in regression.scenario_yaml


def test_deploy_gate_decision_matrix():
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "certified"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=1,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "blocked"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=1,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "insufficient_coverage"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
        contract_coverage=80,
    ).value == "insufficient_coverage"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=1,
        suite_pass_rate=100,
    ).value == "monitor_only"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=50,
    ).value == "needs_human_review"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
        pending_policy_suggestions=1,
    ).value == "needs_human_review"
