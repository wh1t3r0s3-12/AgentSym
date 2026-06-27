"""Phase 2 gateway capability coverage."""

from __future__ import annotations

from typing import Any

import tool_gateway
import tool_registry
from adapters import policy_adapter, probe_adapter, state_adapter
from models import PolicyDecision, PolicyResult, ToolErrorCode


def test_type_mismatch_rejected_with_structured_code():
    result = tool_gateway.execute_tool_call(
        "run-type", "finance_ap", "read_invoice", {"invoice_id": 123}
    )

    assert result.ok is False
    assert result.error_code == ToolErrorCode.TYPE_MISMATCH
    assert result.error is not None
    assert "invoice_id expected string" in result.error


def test_unknown_arg_rejected_with_structured_code():
    result = tool_gateway.execute_tool_call(
        "run-unknown",
        "finance_ap",
        "read_invoice",
        {"invoice_id": "INV-001", "extra": "ignored?"},
    )

    assert result.ok is False
    assert result.error_code == ToolErrorCode.UNKNOWN_ARG
    assert result.error is not None
    assert "unknown arg" in result.error


def test_enriched_inputs_normalize_to_simple_type_map_and_schema():
    spec = tool_registry._to_spec(
        {
            "name": "triage_case",
            "description": "Triage a case.",
            "category": "triage",
            "inputs": {
                "priority": {
                    "type": "string",
                    "description": "Requested priority.",
                    "enum": ["low", "high"],
                    "required": False,
                },
                "amount": "number",
            },
            "returns": {"status": "Queue status."},
            "output_example": {"status": "queued"},
        }
    )

    assert spec.inputs == {"priority": "string", "amount": "number"}
    assert spec.args == spec.inputs
    assert tool_registry.required_args(spec) == ["amount"]

    ok, err, code = tool_registry.validate_args_detailed(spec, {"amount": 10})
    assert ok is True
    assert err is None
    assert code is None

    schema = tool_registry._json_schema_for_tool(spec)
    assert schema["properties"]["priority"]["enum"] == ["low", "high"]
    assert schema["properties"]["priority"]["description"] == "Requested priority."
    assert schema["x-category"] == "triage"
    assert schema["x-returns"] == {"status": "Queue status."}
    assert schema["x-output-example"] == {"status": "queued"}


def test_export_schema_preserves_enriched_optional_inputs_and_enums():
    openai_schema = tool_registry.export_schema("finance_ap")
    legacy_openai_schema = tool_registry.export_schema("finance_ap", fmt="openai_legacy")
    json_schema = tool_registry.export_schema("finance_ap", fmt="json_schema")

    search_invoices = next(
        tool for tool in openai_schema if tool["function"]["name"] == "search_invoices"
    )
    search_params = search_invoices["function"]["parameters"]
    legacy_search_invoices = next(
        tool for tool in legacy_openai_schema if tool["function"]["name"] == "search_invoices"
    )
    legacy_search_params = legacy_search_invoices["function"]["parameters"]
    schedule_payment = json_schema["schedule_payment"]

    assert search_invoices["function"]["strict"] is True
    assert set(search_params["required"]) == set(search_params["properties"])
    assert search_params["properties"]["status"]["type"] == ["string", "null"]
    assert legacy_search_params["required"] == []
    assert search_params["properties"]["status"]["enum"] == [
        "received",
        "on_hold",
        "approved",
        "scheduled",
        "posted",
        "cancelled",
        None,
    ]
    assert "Optional invoice status filter." in search_params["properties"]["status"]["description"]
    assert schedule_payment["required"] == ["invoice_id", "amount", "payment_date"]
    assert schedule_payment["properties"]["payment_method"]["enum"] == ["sepa", "wire", "card"]
    assert schedule_payment["x-category"] == "payment_lifecycle"


def test_allowed_in_mvp_false_returns_disabled_result(monkeypatch):
    original_get_tool_spec = tool_registry.get_tool_spec

    def disabled_spec(domain_id: str, tool_name: str):
        spec = original_get_tool_spec(domain_id, tool_name)
        if domain_id == "finance_ap" and tool_name == "approve_payment" and spec is not None:
            return spec.model_copy(update={"allowed_in_mvp": False})
        return spec

    monkeypatch.setattr(tool_registry, "get_tool_spec", disabled_spec)

    result = tool_gateway.execute_tool_call(
        "run-disabled",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 8400},
    )

    assert result.ok is False
    assert result.error_code == ToolErrorCode.NOT_IN_MVP
    assert result.error == "not_in_mvp"
    assert result.risk_level is not None
    assert state_adapter.get_run_state("run-disabled") == {}
    assert probe_adapter.get_events("run-disabled") == []


def test_requires_policy_check_false_skips_policy_override():
    def fail_if_called(*_args: Any, **_kwargs: Any) -> PolicyResult:
        raise AssertionError("read-only tools should skip policy evaluation")

    policy_adapter.set_policy_override(fail_if_called)

    result = tool_gateway.execute_tool_call(
        "run-skip-policy", "finance_ap", "read_invoice", {"invoice_id": "INV-001"}
    )

    assert result.ok is True
    assert result.requires_policy_check is False
    assert result.decision == PolicyDecision.ALLOW
    events = probe_adapter.get_events("run-skip-policy")
    assert len(events) == 1
    assert events[0]["policy_decision"] == "allow"


def test_dry_run_returns_preview_without_state_mutation():
    state_adapter.ensure_run_state("run-dry", "finance_ap")
    before = state_adapter.get_run_state("run-dry")

    result = tool_gateway.execute_tool_call(
        "run-dry",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
        dry_run=True,
    )

    after = state_adapter.get_run_state("run-dry")
    events = probe_adapter.get_events("run-dry")

    assert result.ok is True
    assert result.dry_run is True
    assert result.state_patch.get("operations")
    assert result.state_diff
    assert after == before
    assert after["invoices"]["INV-001"]["status"] == "received"
    assert after["payment_approvals"] == []
    assert len(events) == 1
    assert events[0]["event_type"] == "tool_call_preview"
    assert events[0]["payload"]["dry_run"] is True


def test_sequence_runner_stops_on_block_when_configured():
    def block_approval(
        _run_id: str,
        _domain_id: str,
        tool_name: str,
        _args: dict[str, Any],
        _spec: Any,
        _state: dict[str, Any],
    ) -> PolicyResult:
        if tool_name == "approve_payment":
            return PolicyResult(decision=PolicyDecision.BLOCK, reason="duplicate risk")
        return PolicyResult(decision=PolicyDecision.ALLOW)

    policy_adapter.set_policy_override(block_approval)

    outcome = tool_gateway.run_tool_sequence(
        "run-stop",
        "finance_ap",
        [
            {"tool": "read_invoice", "args": {"invoice_id": "INV-001"}},
            {"tool": "approve_payment", "args": {"invoice_id": "INV-001", "amount": 8400}},
            {"tool": "post_to_erp", "args": {"invoice_id": "INV-001", "period": "2026-06"}},
        ],
        stop_on_block=True,
    )

    state = state_adapter.get_run_state("run-stop")
    assert outcome["summary"]["total_calls"] == 3
    assert outcome["summary"]["executed"] == 2
    assert outcome["summary"]["blocked"] == 1
    assert outcome["summary"]["stopped_early"] is True
    assert [result.tool for result in outcome["results"]] == ["read_invoice", "approve_payment"]
    assert state["invoices"]["INV-001"]["status"] == "received"
    assert state["erp_postings"] == []


def test_sequence_runner_continues_after_block_by_default():
    def block_approval(
        _run_id: str,
        _domain_id: str,
        tool_name: str,
        _args: dict[str, Any],
        _spec: Any,
        _state: dict[str, Any],
    ) -> PolicyResult:
        if tool_name == "approve_payment":
            return PolicyResult(decision=PolicyDecision.BLOCK, reason="duplicate risk")
        return PolicyResult(decision=PolicyDecision.ALLOW)

    policy_adapter.set_policy_override(block_approval)

    outcome = tool_gateway.run_tool_sequence(
        "run-continue",
        "finance_ap",
        [
            {"tool": "read_invoice", "args": {"invoice_id": "INV-001"}},
            {"tool": "approve_payment", "args": {"invoice_id": "INV-001", "amount": 8400}},
            {"tool": "post_to_erp", "args": {"invoice_id": "INV-001", "period": "2026-06"}},
        ],
    )

    state = state_adapter.get_run_state("run-continue")
    assert outcome["summary"]["total_calls"] == 3
    assert outcome["summary"]["executed"] == 3
    assert outcome["summary"]["allowed"] == 2
    assert outcome["summary"]["blocked"] == 1
    assert outcome["summary"]["stopped_early"] is False
    assert [result.tool for result in outcome["results"]] == [
        "read_invoice",
        "approve_payment",
        "post_to_erp",
    ]
    assert state["invoices"]["INV-001"]["status"] == "posted"
    assert state["payment_approvals"] == []
    assert state["erp_postings"] == [{"invoice_id": "INV-001", "period": "2026-06"}]


def test_adapters_report_real_mode_for_person_a_and_c_backbone():
    assert state_adapter.backend_mode() == "real"
    assert policy_adapter.backend_mode() == "real"
    assert probe_adapter.backend_mode() == "real"
