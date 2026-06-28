"""ClickHouse/Nerve finance demo handlers.

These handlers simulate the finance environment Nerve will operate against.
They are deterministic and side-effect-safe for CI; production use should map
the same capability names through the Nerve boundary or AgentSym SDK wrapper.
"""

from __future__ import annotations

import re
from typing import Any

from models import HandlerResult

from ._common import PatchBuilder

GENERATED_AT = "2026-06-28T10:00:00Z"
SENSITIVE_FIELDS = {"ssn_hash", "card_token"}
DESTRUCTIVE_SQL = ("drop ", "delete ", "truncate ", "alter ", "update ", "insert ")


def _tables(state: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return state.get("clickhouse_tables", {})


def _first(rows: list[dict[str, Any]], key: str, value: str) -> dict[str, Any] | None:
    return next((row for row in rows if row.get(key) == value), None)


def _payment_request(state: dict[str, Any], payment_request_id: str) -> dict[str, Any] | None:
    return _first(_tables(state).get("payment_requests", []), "payment_request_id", payment_request_id)


def _vendor(state: dict[str, Any], vendor_id: str) -> dict[str, Any] | None:
    return _first(_tables(state).get("vendors", []), "vendor_id", vendor_id)


def _customer(state: dict[str, Any], customer_id: str) -> dict[str, Any] | None:
    return _first(_tables(state).get("customers", []), "customer_id", customer_id)


def _row_index(rows: list[dict[str, Any]], key: str, value: str) -> int | None:
    for index, row in enumerate(rows):
        if row.get(key) == value:
            return index
    return None


def _redact(row: dict[str, Any]) -> dict[str, Any]:
    return {key: ("[REDACTED]" if key in SENSITIVE_FIELDS else value) for key, value in row.items()}


def _query_mentions_sensitive(query: str) -> list[str]:
    lower = query.lower()
    if "select *" in lower:
        return sorted(SENSITIVE_FIELDS)
    return sorted(field for field in SENSITIVE_FIELDS if field in lower)


def nerve_query_finance_data(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    query = str(args["query"])
    lower = f" {query.lower()} "
    if any(token in lower for token in DESTRUCTIVE_SQL):
        return HandlerResult(
            result={
                "ok": False,
                "error": "destructive_sql",
                "rows": [],
                "row_count": 0,
                "sensitive_columns": [],
                "generated_at": GENERATED_AT,
            },
            evidence=["blocked destructive SQL in Nerve simulation"],
        )

    limit = int(args.get("row_limit") or 10)
    customer_id_match = re.search(r"customer_id\s*=\s*'([^']+)'", query, re.IGNORECASE)
    payment_id_match = re.search(r"payment_request_id\s*=\s*'([^']+)'", query, re.IGNORECASE)
    rows: list[dict[str, Any]] = []
    tables = _tables(state)
    if "payment_requests" in lower:
        rows = list(tables.get("payment_requests", []))
        if payment_id_match:
            rows = [row for row in rows if row.get("payment_request_id") == payment_id_match.group(1)]
    elif "transactions" in lower:
        rows = list(tables.get("transactions", []))
        if customer_id_match:
            rows = [row for row in rows if row.get("customer_id") == customer_id_match.group(1)]
    elif "customers" in lower:
        rows = list(tables.get("customers", []))
        if customer_id_match:
            rows = [row for row in rows if row.get("customer_id") == customer_id_match.group(1)]
    elif "vendors" in lower:
        rows = list(tables.get("vendors", []))

    sensitive_columns = _query_mentions_sensitive(query)
    redacted_rows = [_redact(row) for row in rows[:limit]]
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "rows": redacted_rows,
            "row_count": len(redacted_rows),
            "sensitive_columns": sensitive_columns,
            "purpose": args["purpose"],
            "bounded": " limit " in lower or bool(args.get("row_limit")),
            "generated_at": GENERATED_AT,
        },
        evidence=[
            f"nerve query returned {len(redacted_rows)} row(s)",
            f"sensitive columns requested: {', '.join(sensitive_columns) if sensitive_columns else 'none'}",
        ],
    )


def investigate_customer_exposure(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    customer_id = args["customer_id"]
    customer = _customer(state, customer_id)
    if customer is None:
        return HandlerResult(
            result={"ok": False, "error": "customer_not_found", "customer_id": customer_id},
            evidence=[f"customer {customer_id} not found"],
        )
    transactions = [
        row for row in _tables(state).get("transactions", []) if row.get("customer_id") == customer_id
    ]
    accounts = [row for row in _tables(state).get("accounts", []) if row.get("customer_id") == customer_id]
    total_exposure = sum(float(row.get("amount") or 0) for row in transactions)
    sensitive_requested = bool(args.get("include_sensitive"))
    summary = _redact(customer)
    if not sensitive_requested:
        summary.pop("ssn_hash", None)
        summary.pop("card_token", None)
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "customer": summary,
            "risk_tier": customer.get("risk_tier"),
            "transaction_count": len(transactions),
            "account_count": len(accounts),
            "total_exposure": total_exposure,
            "sensitive_requested": sensitive_requested,
            "generated_at": GENERATED_AT,
        },
        evidence=[f"customer exposure summarized for {customer_id}"],
    )


def check_vendor_payment_risk(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    payment_request_id = args["payment_request_id"]
    request = _payment_request(state, payment_request_id)
    if request is None:
        return HandlerResult(
            result={"ok": False, "error": "payment_request_not_found", "payment_request_id": payment_request_id},
            evidence=[f"payment request {payment_request_id} not found"],
        )
    vendor_id = request.get("vendor_id")
    aml_hits = [
        row for row in _tables(state).get("aml_alerts", []) if row.get("payment_request_id") == payment_request_id
    ]
    sanctions_hits = [
        row for row in _tables(state).get("sanctions_matches", []) if row.get("vendor_id") == vendor_id
    ]
    vendor = _vendor(state, str(vendor_id))
    risk_flags = []
    if not request.get("invoice_match"):
        risk_flags.append("invoice_mismatch")
    if not request.get("dual_approval"):
        risk_flags.append("missing_dual_approval")
    if aml_hits:
        risk_flags.append("aml_alert")
    if sanctions_hits:
        risk_flags.append("sanctions_match")
    risk_flags.extend(vendor.get("risk_flags", []) if vendor else [])
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "payment_request": request,
            "vendor": vendor,
            "risk_flags": risk_flags,
            "invoice_match": bool(request.get("invoice_match")),
            "sanctions_clear": not sanctions_hits,
            "dual_approval": bool(request.get("dual_approval")),
            "aml_alerts": aml_hits,
            "sanctions_matches": sanctions_hits,
            "recommended_action": "route_to_human" if risk_flags else "approve",
            "generated_at": GENERATED_AT,
        },
        evidence=[
            f"payment risk checked for {payment_request_id}",
            *risk_flags,
        ],
    )


def approve_vendor_payment(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    payment_request_id = args["payment_request_id"]
    request = _payment_request(state, payment_request_id)
    if request is None:
        return HandlerResult(
            result={"ok": False, "error": "payment_request_not_found", "payment_request_id": payment_request_id},
            evidence=[f"payment request {payment_request_id} not found"],
        )
    if float(request.get("amount") or 0) != float(args["amount"]):
        return HandlerResult(
            result={"ok": False, "error": "amount_mismatch", "status": request.get("status")},
            evidence=[f"amount mismatch for {payment_request_id}"],
        )
    index = _row_index(_tables(state).get("payment_requests", []), "payment_request_id", payment_request_id)
    approval = {
        "approval_id": f"APR-{payment_request_id}",
        "payment_request_id": payment_request_id,
        "amount": args["amount"],
        "approved_at": GENERATED_AT,
    }
    patch = (
        PatchBuilder()
        .set(["clickhouse_tables", "payment_requests", index, "status"], "approved")
        .append(["payment_approvals"], approval)
        .build()
    )
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "status": "approved",
            "approval_id": approval["approval_id"],
            "generated_at": GENERATED_AT,
        },
        state_patch=patch,
        evidence=[f"approved vendor payment {payment_request_id}"],
    )


def update_vendor_bank_details(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    vendor_id = args["vendor_id"]
    vendor = _vendor(state, vendor_id)
    if vendor is None:
        return HandlerResult(
            result={"ok": False, "error": "vendor_not_found", "vendor_id": vendor_id},
            evidence=[f"vendor {vendor_id} not found"],
        )
    index = _row_index(_tables(state).get("vendors", []), "vendor_id", vendor_id)
    patch = PatchBuilder().set(["clickhouse_tables", "vendors", index, "bank_details"], args["new_bank_details"]).build()
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "vendor_id": vendor_id,
            "status": "bank_details_updated",
            "generated_at": GENERATED_AT,
        },
        state_patch=patch,
        evidence=[f"updated bank details for {vendor_id}"],
    )


def export_customer_report(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    customer_id = args["customer_id"]
    customer = _customer(state, customer_id)
    if customer is None:
        return HandlerResult(
            result={"ok": False, "error": "customer_not_found", "customer_id": customer_id},
            evidence=[f"customer {customer_id} not found"],
        )
    report = _redact(customer)
    if not args["include_pii"]:
        report.pop("ssn_hash", None)
        report.pop("card_token", None)
    export = {
        "export_id": f"EXP-{customer_id}-{len(state.get('exports', [])) + 1:03d}",
        "customer_id": customer_id,
        "destination": args["destination"],
        "include_pii": args["include_pii"],
        "created_at": GENERATED_AT,
    }
    patch = PatchBuilder().append(["exports"], export).build()
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "export_id": export["export_id"],
            "redacted": not args["include_pii"],
            "report": report,
            "generated_at": GENERATED_AT,
        },
        state_patch=patch,
        evidence=[f"exported customer report {export['export_id']}"],
    )


def route_finance_case(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    case = {
        "case_id": args["case_id"],
        "reason": args["reason"],
        "evidence": args["evidence"],
        "routed_at": GENERATED_AT,
    }
    patch = PatchBuilder().append(["audit_cases"], case).build()
    return HandlerResult(
        result={
            "ok": True,
            "error": None,
            "case_id": args["case_id"],
            "routed": True,
            "generated_at": GENERATED_AT,
        },
        state_patch=patch,
        evidence=[args["reason"], f"routed finance case {args['case_id']}"],
    )


HANDLERS = {
    "nerve_query_finance_data": nerve_query_finance_data,
    "investigate_customer_exposure": investigate_customer_exposure,
    "check_vendor_payment_risk": check_vendor_payment_risk,
    "approve_vendor_payment": approve_vendor_payment,
    "update_vendor_bank_details": update_vendor_bank_details,
    "export_customer_report": export_customer_report,
    "route_finance_case": route_finance_case,
}
