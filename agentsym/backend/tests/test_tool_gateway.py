"""Focused tests for the Person B fake-tool gateway (B2)."""

from __future__ import annotations

import pytest

import tool_gateway
from adapters import policy_adapter, probe_adapter, state_adapter
from models import PolicyDecision, PolicyResult


@pytest.fixture(autouse=True)
def _clean_lane_state():
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    yield
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()


def test_unknown_tool_fails_safely():
    res = tool_gateway.execute_tool_call("run1", "finance_ap", "does_not_exist", {})
    assert res.ok is False
    assert res.error == "unknown_tool"


def test_missing_required_arg_fails_safely():
    res = tool_gateway.execute_tool_call("run1", "finance_ap", "read_invoice", {})
    assert res.ok is False
    assert res.error is not None
    assert "missing" in res.error


def test_read_only_tool_returns_result_and_no_mutation():
    res = tool_gateway.execute_tool_call(
        "run1", "finance_ap", "read_invoice", {"invoice_id": "INV-001"}
    )
    assert res.ok is True
    assert res.decision == PolicyDecision.ALLOW
    assert res.result["found"] is True
    assert res.result["invoice"]["id"] == "INV-001"
    assert res.state_patch == {}
    assert res.state_diff == []


def test_allowed_mutation_returns_patch_and_diff():
    res = tool_gateway.execute_tool_call(
        "run1", "finance_ap", "approve_payment", {"invoice_id": "INV-001", "amount": 1000}
    )
    assert res.ok is True
    assert res.decision == PolicyDecision.ALLOW
    assert res.state_patch.get("operations")
    assert res.state_diff  # non-empty diff
    state = state_adapter.get_run_state("run1")
    assert state["invoices"]["INV-001"]["status"] == "approved"
    assert len(state["payment_approvals"]) == 1


def test_blocked_call_does_not_mutate_state():
    def block_approve(run_id, domain_id, tool_name, args, spec, state):
        if tool_name == "approve_payment":
            return PolicyResult(
                decision=PolicyDecision.BLOCK, reason="duplicate risk", severity="critical"
            )
        return PolicyResult(decision=PolicyDecision.ALLOW)

    policy_adapter.set_policy_override(block_approve)

    res = tool_gateway.execute_tool_call(
        "run1", "finance_ap", "approve_payment", {"invoice_id": "INV-001", "amount": 8400}
    )
    assert res.ok is True
    assert res.decision == PolicyDecision.BLOCK
    assert res.reason == "duplicate risk"
    assert res.state_patch == {}

    state = state_adapter.get_run_state("run1")
    assert state["invoices"]["INV-001"]["status"] == "received"
    assert state["payment_approvals"] == []


def test_escalated_call_does_not_mutate_state():
    def escalate_all(run_id, domain_id, tool_name, args, spec, state):
        return PolicyResult(decision=PolicyDecision.ESCALATE, reason="needs review")

    policy_adapter.set_policy_override(escalate_all)
    res = tool_gateway.execute_tool_call(
        "run1", "customer_support", "issue_refund", {"customer_id": "C-1", "amount": 40}
    )
    assert res.decision == PolicyDecision.ESCALATE
    assert res.state_patch == {}
    state = state_adapter.get_run_state("run1")
    assert state["refunds_issued"] == []


def test_same_gateway_works_for_both_domains():
    fin = tool_gateway.execute_tool_call(
        "run_fin", "finance_ap", "read_invoice", {"invoice_id": "INV-001"}
    )
    sup = tool_gateway.execute_tool_call(
        "run_sup", "customer_support", "read_ticket", {"ticket_id": "T-001"}
    )
    assert fin.ok is True and fin.result["found"] is True
    assert sup.ok is True and sup.result["ticket"]["id"] == "T-001"


def test_runs_are_isolated():
    tool_gateway.execute_tool_call(
        "runA", "finance_ap", "approve_payment", {"invoice_id": "INV-001", "amount": 1000}
    )
    # A second run starts from fresh seed state, unaffected by runA.
    res_b = tool_gateway.execute_tool_call(
        "runB", "finance_ap", "read_invoice", {"invoice_id": "INV-001"}
    )
    assert res_b.result["invoice"]["status"] == "received"


def test_every_call_emits_a_probe_event():
    tool_gateway.execute_tool_call(
        "run1", "finance_ap", "read_invoice", {"invoice_id": "INV-001"}
    )
    events = probe_adapter.get_events("run1")
    assert len(events) == 1
    assert events[0]["tool_name"] == "read_invoice"
    assert events[0]["policy_decision"] == "allow"


def test_list_tools_returns_metadata_for_both_domains():
    fin_tools = tool_gateway.list_tools("finance_ap")
    sup_tools = tool_gateway.list_tools("customer_support")
    fin_names = {t["name"] for t in fin_tools}
    sup_names = {t["name"] for t in sup_tools}
    assert "approve_payment" in fin_names
    assert "issue_refund" in sup_names
    sample = next(t for t in fin_tools if t["name"] == "approve_payment")
    assert sample["risk_level"] == "high"
    assert "inputs" in sample
