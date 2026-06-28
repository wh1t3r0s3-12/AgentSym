"""Workstream C: counterfactual force-execute + contract block context (#7,8)."""

from __future__ import annotations

import app as backend_app
import tool_gateway
from adapters import state_adapter
from models import PolicyDecision


def _block_run_with_enforced_contract(run_id: str) -> None:
    state_adapter.ensure_run_state(run_id, "finance_ap")
    state = state_adapter.get_run_state(run_id)
    state["enforce_contract_evidence"] = True  # force the high-risk contract gate
    state_adapter.set_run_state(run_id, state)


def test_counterfactual_shows_would_change_for_blocked_high_risk_call():
    run_id = "cf-blocked"
    _block_run_with_enforced_contract(run_id)
    before = backend_app.get_run_state(run_id)["state"]

    cf = backend_app.counterfactual_tool_call(
        run_id,
        backend_app.ToolCallRequest(
            domain_id="finance_ap",
            tool="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
        ),
    )
    after = backend_app.get_run_state(run_id)["state"]

    assert cf["decision"] in {"block", "escalate"}
    # The whole point of #7: would_change is populated even though it was blocked.
    assert cf["would_change"], "blocked high-risk call should still preview a damage diff"
    # And nothing was persisted.
    assert cf["state_preserved"] is True
    assert before == after


def test_blocked_result_surfaces_safe_recovery_actions():
    run_id = "cf-recovery"
    _block_run_with_enforced_contract(run_id)

    result = tool_gateway.execute_tool_call(
        run_id,
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
        preview_blocked=True,
    )
    assert result.decision == PolicyDecision.BLOCK
    assert result.missing_requirements, "block should name the missing contract evidence"
    assert isinstance(result.safe_recovery_actions, list)
    assert result.would_change, "preview_blocked should populate would_change"


def test_preview_blocked_does_not_persist_state():
    run_id = "cf-nopersist"
    _block_run_with_enforced_contract(run_id)
    before = state_adapter.get_run_state(run_id)

    tool_gateway.execute_tool_call(
        run_id,
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
        preview_blocked=True,
    )
    after = state_adapter.get_run_state(run_id)
    assert before == after, "counterfactual preview must never mutate live state"
