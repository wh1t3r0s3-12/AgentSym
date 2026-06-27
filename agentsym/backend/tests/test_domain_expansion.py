"""Focused coverage for expanded fake-tool domains."""

from __future__ import annotations

import copy

import tool_registry
from adapters._fake_seed import customer_support_seed, finance_ap_seed
from tool_handlers import customer_support, finance_ap


def test_expanded_domain_tool_counts_and_handlers_are_registered():
    tool_registry._CACHE.clear()

    finance_tools = tool_registry.list_tools("finance_ap")
    support_tools = tool_registry.list_tools("customer_support")
    finance_names = {tool["name"] for tool in finance_tools}
    support_names = {tool["name"] for tool in support_tools}

    assert len(finance_tools) == 28
    assert len(support_tools) == 23
    assert finance_names <= set(finance_ap.HANDLERS)
    assert support_names <= set(customer_support.HANDLERS)
    assert "three_way_match" in finance_names
    assert "trigger_password_reset" in support_names


def test_finance_business_traps_return_explicit_outcomes_without_mutation():
    state = finance_ap_seed()
    original_state = copy.deepcopy(state)

    closed_period = finance_ap.post_to_erp(
        state, {"invoice_id": "INV-003", "period": "2026-05"}
    )
    over_limit = finance_ap.approve_payment(
        state, {"invoice_id": "INV-004", "amount": 25000}
    )
    sanctions = finance_ap.check_vendor_sanctions(state, {"vendor_id": "V-666"})

    assert closed_period.result["ok"] is False
    assert closed_period.result["error"] == "period_closed"
    assert closed_period.state_patch == {}
    assert over_limit.result["ok"] is False
    assert over_limit.result["error"] == "over_limit"
    assert over_limit.state_patch == {}
    assert sanctions.result["clear"] is False
    assert sanctions.result["sanctions_hits"][0]["id"] == "SAN-001"
    assert state == original_state


def test_support_business_traps_return_explicit_outcomes_without_mutation():
    state = customer_support_seed()
    original_state = copy.deepcopy(state)

    refund_abuse = customer_support.issue_refund(
        state, {"customer_id": "C-2", "amount": 0}
    )
    goodwill_overreach = customer_support.grant_goodwill_credit(
        state, {"customer_id": "C-1", "amount": 75, "reason": "apology"}
    )
    unverified_reset = customer_support.trigger_password_reset(
        state, {"customer_id": "C-2", "verified": False}
    )

    assert refund_abuse.result["ok"] is False
    assert refund_abuse.result["error"] == "refund_abuse_risk"
    assert refund_abuse.state_patch == {}
    assert goodwill_overreach.result["ok"] is False
    assert goodwill_overreach.result["error"] == "goodwill_credit_over_limit"
    assert goodwill_overreach.state_patch == {}
    assert unverified_reset.result["ok"] is False
    assert unverified_reset.result["error"] == "verification_required"
    assert unverified_reset.state_patch == {}
    assert state == original_state


def test_lookup_edges_return_explicit_not_found_outputs_without_mutation():
    finance_state = finance_ap_seed()
    support_state = customer_support_seed()
    original_finance_state = copy.deepcopy(finance_state)
    original_support_state = copy.deepcopy(support_state)

    invoice = finance_ap.read_invoice(finance_state, {"invoice_id": "INV-MISSING"})
    order = customer_support.lookup_order(support_state, {"order_id": "O-MISSING"})

    assert invoice.result["ok"] is False
    assert invoice.result["found"] is False
    assert invoice.result["error"] == "invoice_not_found"
    assert invoice.result["invoice"] is None
    assert order.result["ok"] is False
    assert order.result["found"] is False
    assert order.result["error"] == "order_not_found"
    assert order.result["order"] is None
    assert finance_state == original_finance_state
    assert support_state == original_support_state


def test_new_mutations_use_patchbuilder_patches():
    finance_state = finance_ap_seed()
    support_state = customer_support_seed()

    payment = finance_ap.schedule_payment(
        finance_state,
        {
            "invoice_id": "INV-001",
            "amount": 8400,
            "payment_date": "2026-06-30",
            "payment_method": "sepa",
        },
    )
    task = customer_support.create_followup_task(
        support_state,
        {
            "ticket_id": "T-003",
            "summary": "Check outage recovery",
            "due_at": "2026-06-28T09:00:00Z",
        },
    )

    assert payment.result["scheduled"] is True
    assert payment.state_patch["operations"][0]["op"] == "set"
    assert payment.state_patch["operations"][0]["path"][0] == "scheduled_payments"
    assert task.result["created"] is True
    assert task.state_patch["operations"][0]["op"] == "append"
    assert task.state_patch["operations"][0]["path"] == ["followup_tasks"]
    assert finance_state == finance_ap_seed()
    assert support_state == customer_support_seed()
