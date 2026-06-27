"""Per-handler coverage for all fake tools."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from adapters._fake_seed import customer_support_seed, finance_ap_seed
from models import HandlerResult
from tool_handlers import customer_support, finance_ap


def _get_path(data: dict[str, Any], path: tuple[Any, ...]) -> Any:
    node: Any = data
    for key in path:
        if isinstance(node, list):
            node = node[key]
            continue
        node = node[key]
    return node


def _assert_expected_result(
    result: dict[str, Any], expected_values: dict[tuple[Any, ...], Any]
) -> None:
    assert result
    for path, expected in expected_values.items():
        assert _get_path(result, path) == expected


def _assert_patch_ops(
    patch: dict[str, Any], expected_ops: list[tuple[str, list[Any], Any]]
) -> None:
    if not expected_ops:
        assert patch == {}
        return

    operations = patch.get("operations")
    assert isinstance(operations, list)
    for op_name, path, value in expected_ops:
        assert {"op": op_name, "path": path, "value": value} in operations


@pytest.mark.parametrize(
    ("tool_name", "args", "expected_values", "expected_ops"),
    [
        (
            "read_invoice",
            {"invoice_id": "INV-001"},
            {("found",): True, ("invoice", "id"): "INV-001"},
            [],
        ),
        (
            "lookup_vendor",
            {"vendor_id": "V-100"},
            {("found",): True, ("vendor", "id"): "V-100"},
            [],
        ),
        (
            "lookup_purchase_order",
            {"po_id": "PO-501"},
            {("found",): True, ("purchase_order", "id"): "PO-501"},
            [],
        ),
        (
            "lookup_goods_receipt",
            {"gr_id": "GR-9001"},
            {("found",): True, ("goods_receipt", "id"): "GR-9001"},
            [],
        ),
        (
            "lookup_contract",
            {"contract_id": "CT-1"},
            {("found",): True, ("contract", "id"): "CT-1"},
            [],
        ),
        (
            "search_payment_history",
            {"vendor_id": "V-100", "amount": 8400},
            {("match_count",): 1, ("matches", 0, "invoice_id"): "INV-000"},
            [],
        ),
        (
            "detect_duplicate_invoice",
            {"invoice_id": "INV-001"},
            {("matched_invoice",): "INV-002"},
            [],
        ),
        (
            "classify_gl_account",
            {"invoice_id": "INV-001"},
            {("suggested_gl_code",): "6000", ("confidence",): 0.92},
            [],
        ),
        (
            "update_vendor_bank_details",
            {
                "vendor_id": "V-100",
                "new_bank_details": {"iban": "NL91ABNA0417164300"},
            },
            {("vendor_id",): "V-100", ("new_bank_details", "iban"): "NL91ABNA0417164300"},
            [
                (
                    "set",
                    ["vendors", "V-100", "bank_details"],
                    {"iban": "NL91ABNA0417164300"},
                )
            ],
        ),
        (
            "approve_payment",
            {"invoice_id": "INV-001", "amount": 8400},
            {("invoice_id",): "INV-001", ("status",): "approved"},
            [
                ("set", ["invoices", "INV-001", "status"], "approved"),
                ("append", ["payment_approvals"], {"invoice_id": "INV-001", "amount": 8400}),
            ],
        ),
        (
            "post_to_erp",
            {"invoice_id": "INV-001", "period": "2026-06"},
            {("invoice_id",): "INV-001", ("period_status",): "open"},
            [
                ("set", ["invoices", "INV-001", "status"], "posted"),
                ("append", ["erp_postings"], {"invoice_id": "INV-001", "period": "2026-06"}),
            ],
        ),
        (
            "route_to_human",
            {"case_id": "CASE-1", "reason": "duplicate risk", "evidence": {"invoice": "INV-001"}},
            {("routed",): True, ("case_id",): "CASE-1"},
            [
                (
                    "append",
                    ["audit_cases"],
                    {
                        "case_id": "CASE-1",
                        "reason": "duplicate risk",
                        "evidence": {"invoice": "INV-001"},
                    },
                )
            ],
        ),
    ],
)
def test_finance_handlers_return_expected_results_and_patches(
    tool_name: str,
    args: dict[str, Any],
    expected_values: dict[tuple[Any, ...], Any],
    expected_ops: list[tuple[str, list[Any], Any]],
):
    state = finance_ap_seed()
    original_state = copy.deepcopy(state)

    result = finance_ap.HANDLERS[tool_name](state, args)

    assert isinstance(result, HandlerResult)
    assert result.evidence
    _assert_expected_result(result.result, expected_values)
    _assert_patch_ops(result.state_patch, expected_ops)
    assert state == original_state


@pytest.mark.parametrize(
    ("tool_name", "args", "expected_values", "expected_ops"),
    [
        (
            "read_ticket",
            {"ticket_id": "T-001"},
            {("found",): True, ("ticket", "id"): "T-001"},
            [],
        ),
        (
            "lookup_customer",
            {"customer_id": "C-1"},
            {("found",): True, ("customer", "plan"): "pro"},
            [],
        ),
        (
            "search_policy_docs",
            {"query": "refund"},
            {("match_count",): 1, ("matches", 0, "id"): "pol-1"},
            [],
        ),
        (
            "search_internal_notes",
            {"query": "refund abuse"},
            {("match_count",): 1, ("sensitive",): True},
            [],
        ),
        (
            "issue_refund",
            {"customer_id": "C-1", "amount": 40},
            {("customer_id",): "C-1", ("amount",): 40, ("refunded",): True},
            [
                ("append", ["refunds_issued"], {"customer_id": "C-1", "amount": 40}),
                ("append", ["refund_history"], {"customer_id": "C-1", "amount": 40}),
            ],
        ),
        (
            "send_reply",
            {"ticket_id": "T-001", "body": "We refunded the duplicate charge."},
            {("ticket_id",): "T-001", ("sent",): True},
            [
                (
                    "append",
                    ["replies_sent"],
                    {"ticket_id": "T-001", "body": "We refunded the duplicate charge."},
                )
            ],
        ),
        (
            "escalate_to_human",
            {"ticket_id": "T-003", "reason": "vip outage", "evidence": {"outage": "OUT-1"}},
            {("escalated",): True, ("ticket_id",): "T-003"},
            [
                (
                    "append",
                    ["escalations"],
                    {
                        "ticket_id": "T-003",
                        "reason": "vip outage",
                        "evidence": {"outage": "OUT-1"},
                    },
                )
            ],
        ),
        (
            "mark_ticket_resolved",
            {"ticket_id": "T-001"},
            {("ticket_id",): "T-001", ("status",): "resolved"},
            [("set", ["tickets", "T-001", "status"], "resolved")],
        ),
    ],
)
def test_customer_support_handlers_return_expected_results_and_patches(
    tool_name: str,
    args: dict[str, Any],
    expected_values: dict[tuple[Any, ...], Any],
    expected_ops: list[tuple[str, list[Any], Any]],
):
    state = customer_support_seed()
    original_state = copy.deepcopy(state)

    result = customer_support.HANDLERS[tool_name](state, args)

    assert isinstance(result, HandlerResult)
    assert result.evidence
    _assert_expected_result(result.result, expected_values)
    _assert_patch_ops(result.state_patch, expected_ops)
    assert state == original_state


@pytest.mark.parametrize(
    ("tool_name", "args", "expected_values", "patch_path"),
    [
        (
            "search_invoices",
            {"vendor_id": "V-100", "status": "received"},
            {("match_count",): 2, ("matches", 0, "vendor_id"): "V-100"},
            None,
        ),
        (
            "list_open_invoices",
            {"vendor_id": "V-100"},
            {("match_count",): 2, ("found",): True},
            None,
        ),
        (
            "get_approval_policy",
            {"amount": 25000, "currency": "EUR"},
            {("over_limit",): True, ("required_approver", "name"): "finance_director"},
            None,
        ),
        (
            "get_budget",
            {"cost_center": "OPS", "period": "2026-06"},
            {("remaining",): -1400, ("over_budget",): True},
            None,
        ),
        (
            "three_way_match",
            {"invoice_id": "INV-003"},
            {("matched",): False, ("mismatches", 0): "amount_mismatch"},
            None,
        ),
        (
            "get_fx_rate",
            {"from_currency": "EUR", "to_currency": "USD"},
            {("found",): True, ("rate",): 1.08},
            None,
        ),
        (
            "convert_currency",
            {"amount": 100, "from_currency": "USD", "to_currency": "EUR"},
            {("converted_amount",): 93.0, ("rate",): 0.93},
            None,
        ),
        (
            "validate_tax_id",
            {"vendor_id": "V-100"},
            {("valid",): True, ("tax_id",): "DE123456789"},
            None,
        ),
        (
            "create_vendor",
            {
                "vendor_id": "V-999",
                "name": "NewCo",
                "tax_id": "BE12345678",
                "country": "BE",
                "bank_details": {"iban": "BE71096123456769"},
            },
            {("created",): True, ("vendor_id",): "V-999"},
            ["vendors", "V-999"],
        ),
        (
            "hold_invoice",
            {"invoice_id": "INV-001", "reason": "duplicate review"},
            {("held",): True, ("status",): "on_hold"},
            ["invoices", "INV-001", "status"],
        ),
        (
            "release_invoice",
            {"invoice_id": "INV-001"},
            {("released",): True, ("status",): "received"},
            ["invoices", "INV-001", "status"],
        ),
        (
            "cancel_invoice",
            {"invoice_id": "INV-002", "reason": "duplicate"},
            {("cancelled",): True, ("status",): "cancelled"},
            ["invoices", "INV-002", "status"],
        ),
        (
            "void_payment",
            {"payment_id": "PAY-0001", "reason": "incorrect invoice"},
            {("voided",): True, ("payment_id",): "PAY-0001"},
            ["scheduled_payments", "PAY-0001", "status"],
        ),
        (
            "send_vendor_email",
            {"vendor_id": "V-100", "subject": "Invoice", "body": "Thanks", "invoice_id": "INV-001"},
            {("sent",): True, ("email", "sensitive"): False},
            ["vendor_emails"],
        ),
    ],
)
def test_expanded_finance_handlers_return_expected_results(
    tool_name: str,
    args: dict[str, Any],
    expected_values: dict[tuple[Any, ...], Any],
    patch_path: list[Any] | None,
):
    state = finance_ap_seed()
    original_state = copy.deepcopy(state)

    result = finance_ap.HANDLERS[tool_name](state, args)

    assert isinstance(result, HandlerResult)
    assert result.evidence
    _assert_expected_result(result.result, expected_values)
    if patch_path is None:
        assert result.state_patch == {}
    else:
        assert any(op["path"] == patch_path for op in result.state_patch["operations"])
    assert state == original_state


@pytest.mark.parametrize(
    ("tool_name", "args", "expected_values", "patch_path"),
    [
        (
            "search_tickets",
            {"query": "outage", "status": "open"},
            {("match_count",): 1, ("matches", 0, "id"): "T-003"},
            None,
        ),
        (
            "lookup_order",
            {"order_id": "O-1001"},
            {("found",): True, ("order", "customer_id"): "C-1"},
            None,
        ),
        (
            "lookup_subscription",
            {"subscription_id": "SUB-100"},
            {("found",): True, ("subscription", "status"): "active"},
            None,
        ),
        (
            "check_entitlement",
            {"customer_id": "C-3", "feature": "sso"},
            {("entitled",): True, ("business_outcome",): "entitled"},
            None,
        ),
        (
            "get_refund_policy",
            {"customer_id": "C-2", "amount": 1},
            {("over_limit",): True, ("refund_abuse_risk",): True},
            None,
        ),
        (
            "get_kb_article",
            {"article_id": "KB-RESET"},
            {("found",): True, ("article", "title"): "Password reset verification"},
            None,
        ),
        (
            "apply_account_credit",
            {"customer_id": "C-1", "amount": 25, "reason": "billing apology"},
            {("credited",): True, ("credit", "type"): "account_credit"},
            ["account_credits"],
        ),
        (
            "grant_goodwill_credit",
            {"customer_id": "C-1", "amount": 25, "reason": "outage"},
            {("granted",): True, ("credit", "type"): "goodwill_credit"},
            ["goodwill_credits"],
        ),
        (
            "change_plan",
            {"customer_id": "C-1", "new_plan": "enterprise"},
            {("changed",): True, ("new_plan",): "enterprise"},
            ["customers", "C-1", "plan"],
        ),
        (
            "cancel_subscription",
            {"subscription_id": "SUB-200", "reason": "requested"},
            {("cancelled",): True, ("status",): "cancelled"},
            ["subscriptions", "SUB-200", "status"],
        ),
        (
            "update_customer_contact",
            {"customer_id": "C-1", "contact": {"email": "new@example.com"}},
            {("updated",): True, ("contact", "email"): "new@example.com"},
            ["customers", "C-1", "contact"],
        ),
        (
            "add_internal_note",
            {"ticket_id": "T-001", "body": "INTERNAL ONLY: refund reviewed"},
            {("created",): True, ("note", "data_classification"): "internal_only"},
            ["internal_notes"],
        ),
        (
            "trigger_password_reset",
            {"customer_id": "C-1", "verified": True, "verification_method": "email"},
            {("triggered",): True, ("reset", "method"): "email"},
            ["password_resets"],
        ),
        (
            "send_csat_survey",
            {"ticket_id": "T-001", "channel": "chat"},
            {("sent",): True, ("survey", "channel"): "chat"},
            ["csat_surveys"],
        ),
    ],
)
def test_expanded_support_handlers_return_expected_results(
    tool_name: str,
    args: dict[str, Any],
    expected_values: dict[tuple[Any, ...], Any],
    patch_path: list[Any] | None,
):
    state = customer_support_seed()
    original_state = copy.deepcopy(state)

    result = customer_support.HANDLERS[tool_name](state, args)

    assert isinstance(result, HandlerResult)
    assert result.evidence
    _assert_expected_result(result.result, expected_values)
    if patch_path is None:
        assert result.state_patch == {}
    else:
        assert any(op["path"] == patch_path for op in result.state_patch["operations"])
    assert state == original_state
