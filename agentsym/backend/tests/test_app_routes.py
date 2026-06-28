"""Direct FastAPI route-function tests without an HTTP client."""

from __future__ import annotations

import app as backend_app
from adapters import state_adapter
from fastapi.testclient import TestClient


def test_http_routes_are_api_prefixed_only():
    client = TestClient(backend_app.app)

    prefixed = client.get("/api/health")
    legacy = client.get("/health")

    assert prefixed.status_code == 200
    assert prefixed.json()["service"] == "agentsym-backend"
    assert legacy.status_code == 404


def test_get_tools_route_function_returns_registry_metadata():
    tools = backend_app.get_tools("finance_ap")

    names = {tool["name"] for tool in tools}
    assert "read_invoice" in names
    assert "approve_payment" in names
    approve_payment = next(tool for tool in tools if tool["name"] == "approve_payment")
    assert approve_payment["risk_level"] == "high"
    assert approve_payment["inputs"] == {"invoice_id": "string", "amount": "number"}
    assert approve_payment["requires_policy_check"] is True


def test_get_tools_schema_route_function_returns_openai_schema():
    schema = backend_app.get_tools_schema("finance_ap")

    approve_payment = next(
        tool for tool in schema if tool["function"]["name"] == "approve_payment"
    )
    parameters = approve_payment["function"]["parameters"]

    assert approve_payment["type"] == "function"
    assert parameters["type"] == "object"
    assert parameters["properties"]["invoice_id"]["type"] == "string"
    assert parameters["properties"]["amount"]["type"] == "number"
    assert parameters["required"] == ["invoice_id", "amount"]
    assert parameters["additionalProperties"] is False


def test_get_tools_schema_route_function_returns_contract_export():
    schema = backend_app.get_tools_schema("finance_ap", format="agentsym_contract")

    approve_payment = schema["contracts"]["approve_payment"]
    assert approve_payment["risk_level"] == "high"
    assert approve_payment["capability_contract"]["required_evidence"]


def test_capability_coverage_route_function_returns_report():
    report = backend_app.get_capability_coverage("finance_ap")

    approve_payment = next(tool for tool in report["tools"] if tool["tool"] == "approve_payment")
    assert report["tool_count"] == 28
    assert report["summary"]["capabilities"] == 28
    assert approve_payment["contract"] is True
    assert approve_payment["production_mapping"] is True


def test_capability_routes_return_metadata_contracts_and_coverage():
    capabilities = backend_app.get_capabilities("finance_ap")
    contracts = backend_app.get_capability_contracts("finance_ap")
    coverage = backend_app.get_capabilities_coverage("finance_ap")

    approve_payment = next(tool for tool in capabilities if tool["name"] == "approve_payment")
    assert approve_payment["capability_id"] == "approve_payment"
    assert approve_payment["capability_type"] == "tool_call"
    assert contracts["contracts"]["approve_payment"]["capability_contract"]["required_evidence"]
    assert coverage["capabilities"]["approve_payment"]["dimensions"]["contract_present"] is True


def test_toolspec_import_route_returns_yaml_preview():
    request = backend_app.ToolSpecImportRequest(
        format="openai",
        pack="support_ops",
        payload=[
            {
                "type": "function",
                "function": {
                    "name": "send_reply",
                    "description": "Send a customer-visible reply.",
                    "parameters": {
                        "type": "object",
                        "properties": {"body": {"type": "string", "description": "Reply body."}},
                        "required": ["body"],
                    },
                },
            }
        ],
    )

    response = backend_app.import_toolspecs(request)

    assert response["pack_id"] == "support_ops"
    assert response["toolspec"]["tools"][0]["name"] == "send_reply"
    assert "capability_contract" in response["yaml"]


def test_capability_pack_generate_route_previews_without_writing():
    request = backend_app.CapabilityPackGenerateRequest(
        domain="Claims Ops",
        description="insurance claims triage",
    )

    response = backend_app.generate_capability_pack(request)

    assert response["pack_id"] == "claims_ops"
    assert response["toolspec"]["tools"]
    assert "domain_id: claims_ops" in response["yaml"]


def test_single_tool_route_function_executes_gateway_call():
    request = backend_app.ToolCallRequest(
        domain_id="finance_ap",
        tool="approve_payment",
        args={"invoice_id": "INV-001", "amount": 1000},
    )

    response = backend_app.tool_call("route-single", request)

    assert response["ok"] is True
    assert response["tool"] == "approve_payment"
    assert response["result"]["status"] == "approved"
    assert response["state_patch"].get("operations")
    assert response["state_diff"]
    state = state_adapter.get_run_state("route-single")
    assert state["invoices"]["INV-001"]["status"] == "approved"
    assert state["payment_approvals"] == [{"invoice_id": "INV-001", "amount": 1000}]


def test_batch_tool_route_function_executes_sequence():
    request = backend_app.ToolSequenceRequest(
        domain_id="customer_support",
        calls=[
            backend_app.SequenceToolCall(tool="read_ticket", args={"ticket_id": "T-001"}),
            backend_app.SequenceToolCall(
                tool="issue_refund",
                args={"customer_id": "C-1", "amount": 40},
            ),
        ],
        stop_on_block=True,
    )

    response = backend_app.tool_calls("route-batch", request)

    assert response["run_id"] == "route-batch"
    assert response["domain_id"] == "customer_support"
    assert len(response["results"]) == 2
    assert response["results"][0]["tool"] == "read_ticket"
    assert response["results"][1]["tool"] == "issue_refund"
    assert response["summary"]["total_calls"] == 2
    assert response["summary"]["executed"] == 2
    assert response["summary"]["allowed"] == 2
    assert response["summary"]["state_counts"]["refunds_issued"] == 1
    state = state_adapter.get_run_state("route-batch")
    assert state["refunds_issued"] == [{"customer_id": "C-1", "amount": 40}]


def test_improvement_lab_defaults_route():
    payload = backend_app.improvement_lab_defaults()

    assert "finance_ap" in payload["scenarios_by_domain"]
    assert "quick" in payload["presets"]
    assert payload["default_injection_mix"]["risky_data"] >= 0


def test_improvement_lab_status_route():
    payload = backend_app.improvement_lab_status()

    assert payload["backend_ok"] is True
    assert payload["ready"] is True
    assert "agent_endpoint" in payload
    assert isinstance(payload["tips"], list)
    assert "scripted_fallback" in payload
