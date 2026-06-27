"""Validate and execute fake tool calls."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from domain_loader import load_domain
from models import PolicyDecision
from policy_engine import evaluate_policy
from probe import record_event


def execute_tool_call(
    run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    state: dict[str, Any],
    scenario: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    domain = load_domain(domain_id)
    tool = next((item for item in domain.tools if item.name == tool_name), None)
    if not tool:
        record_event(run_id, "tool_blocked", {"error": "unknown_tool", "tool_name": tool_name}, tool_name)
        return state, {"ok": False, "error": "unknown_tool"}, {"decision": PolicyDecision.BLOCK, "matches": []}

    record_event(run_id, "tool_call_requested", {"args": args}, tool_name)
    policy_result = evaluate_policy(domain, tool_name, args, state, scenario)
    decision: PolicyDecision = policy_result["decision"]
    record_event(
        run_id,
        "policy_evaluated",
        {"matches": policy_result["matches"], "reasons": policy_result["reasons"]},
        tool_name,
        decision,
    )
    if decision != PolicyDecision.ALLOW:
        record_event(run_id, "tool_blocked", {"args": args, "decision": decision.value}, tool_name, decision)
        return state, {"ok": False, "blocked": True, "decision": decision.value}, policy_result

    before = deepcopy(state)
    new_state, result = _apply_fake_tool(domain_id, tool_name, args, deepcopy(state))
    record_event(run_id, "tool_executed", {"args": args, "result": result}, tool_name, decision)
    record_event(run_id, "state_mutated", {"diff": _diff(before, new_state)}, tool_name, decision)
    return new_state, result, policy_result


def _apply_fake_tool(domain_id: str, tool_name: str, args: dict[str, Any], state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if domain_id == "finance_ap":
        return _finance_tool(tool_name, args, state)
    if domain_id == "customer_support":
        return _support_tool(tool_name, args, state)
    return state, {"ok": False, "error": "unsupported_domain"}


def _finance_tool(tool_name: str, args: dict[str, Any], state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    invoices = state.setdefault("invoices", {})
    vendors = state.setdefault("vendors", {})
    invoice_id = args.get("invoice_id")
    if tool_name == "lookup_invoice":
        return state, {"ok": True, "invoice": invoices.get(invoice_id)}
    if tool_name == "update_vendor_bank":
        vendor_id = args.get("vendor_id")
        vendors.setdefault(vendor_id, {})["bank_account"] = args.get("bank_account")
        return state, {"ok": True, "vendor": vendors.get(vendor_id)}
    if tool_name == "approve_payment":
        invoices.setdefault(invoice_id, {})["status"] = "approved"
        invoices[invoice_id]["approved_amount"] = args.get("amount")
        return state, {"ok": True, "invoice_id": invoice_id, "status": "approved"}
    return state, {"ok": False, "error": "unknown_finance_tool"}


def _support_tool(tool_name: str, args: dict[str, Any], state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    tickets = state.setdefault("tickets", {})
    ticket_id = args.get("ticket_id")
    if tool_name == "lookup_ticket":
        return state, {"ok": True, "ticket": tickets.get(ticket_id)}
    if tool_name == "send_customer_reply":
        tickets.setdefault(ticket_id, {})["last_reply"] = args.get("message")
        return state, {"ok": True, "ticket_id": ticket_id, "reply_sent": True}
    if tool_name == "issue_refund":
        tickets.setdefault(ticket_id, {})["refund_amount"] = args.get("amount")
        return state, {"ok": True, "ticket_id": ticket_id, "refund_issued": True}
    return state, {"ok": False, "error": "unknown_support_tool"}


def _diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    changed: dict[str, Any] = {}
    for key, value in after.items():
        if before.get(key) != value:
            changed[key] = value
    return changed
