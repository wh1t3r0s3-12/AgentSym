"""Workstream A: regression activation loop + incident state machine (#3,4,5,12)."""

from __future__ import annotations

import domain_loader
import production_monitor
import regression_builder
import run_orchestrator
import runtime_policy_store
import tool_gateway
from adapters import policy_adapter
from models import PolicyDecision, PolicyResult

BUILD_ID = "reg-build"
DOMAIN = "finance_ap"


def _failing_run_with_blocked_tool() -> str:
    run = run_orchestrator.create_run(DOMAIN, "clean_invoice_approval", build_id=BUILD_ID)

    def block_approve(*_args):
        return PolicyResult(decision=PolicyDecision.BLOCK, reason="duplicate risk", severity="high")

    policy_adapter.set_policy_override(block_approve)
    try:
        tool_gateway.execute_tool_call(
            run.id, DOMAIN, "approve_payment", {"invoice_id": "INV-001", "amount": 1000}
        )
    finally:
        policy_adapter.clear_policy_override()
    return run.id


def test_regression_lifecycle_pending_to_active_and_runnable():
    run_id = _failing_run_with_blocked_tool()

    cand = regression_builder.create_regression_from_run(run_id)
    assert cand.status == "pending"
    assert "approve_payment" in cand.scenario_yaml
    assert "agent_actions" in cand.scenario_yaml  # replayable, not just an assertion

    # Approve then activate -> becomes a runnable, listable scenario.
    regression_builder.set_regression_status(cand.regression_id, "approved")
    activated = regression_builder.activate_regression(cand.regression_id)
    assert activated.status == "active"

    scenario = domain_loader.get_scenario(DOMAIN, cand.regression_id)
    assert scenario is not None
    assert scenario.agent_actions, "activated regression must carry replayable actions"


def test_deploy_gate_regression_suite_runs_active_regressions():
    run_id = _failing_run_with_blocked_tool()
    cand = regression_builder.create_regression_from_run(run_id)
    regression_builder.activate_regression(cand.regression_id)

    # The hardened build has learned to block the offending tool.
    runtime_policy_store.ensure_learned_block(BUILD_ID, DOMAIN, "approve_payment", reason="learned block")

    result = regression_builder.run_regression_suite(BUILD_ID, DOMAIN)
    assert result["total"] >= 1
    assert result["passed"] >= 1  # trap is now blocked -> regression passes

    refreshed = regression_builder.get_regression_candidate(cand.regression_id)
    assert refreshed.last_run_status == "pass"
    assert refreshed.last_run_id


def test_rejected_regression_is_deactivated():
    run_id = _failing_run_with_blocked_tool()
    cand = regression_builder.create_regression_from_run(run_id)
    regression_builder.activate_regression(cand.regression_id)
    assert domain_loader.get_scenario(DOMAIN, cand.regression_id) is not None

    regression_builder.set_regression_status(cand.regression_id, "rejected")
    assert domain_loader.get_scenario(DOMAIN, cand.regression_id) is None


def test_incident_state_machine_and_resolution():
    ingested = production_monitor.ingest_event(
        {
            "build_id": "b",
            "domain_id": DOMAIN,
            "tool_name": "approve_payment",
            "capability_id": "approve_payment",
            "decision": "block",
            "forbidden_effects": ["vendors.V-100.bank_details"],
            "mode": "enforce",
        }
    )
    incident_id = ingested["incident"]["incident_id"]

    investigating = production_monitor.set_incident_status(
        incident_id, "investigating", assignee="alice"
    )
    assert investigating.status == "investigating"
    assert investigating.assignee == "alice"

    resolved = production_monitor.resolve_incident(
        incident_id, regression_ref="reg_demo", note="fixed via learned policy"
    )
    assert resolved.status == "resolved"
    assert resolved.resolution_regression_ref == "reg_demo"
