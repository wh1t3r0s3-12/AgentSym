"""Direct FastAPI route-function tests without an HTTP client."""

from __future__ import annotations

import app as backend_app
from adapters import state_adapter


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


def test_single_tool_route_function_executes_gateway_call():
    request = backend_app.ToolCallRequest(
        domain_id="finance_ap",
        tool="approve_payment",
        args={"invoice_id": "INV-001", "amount": 8400},
    )

    response = backend_app.tool_call("route-single", request)

    assert response["ok"] is True
    assert response["tool"] == "approve_payment"
    assert response["result"]["status"] == "approved"
    assert response["state_patch"].get("operations")
    assert response["state_diff"]
    state = state_adapter.get_run_state("route-single")
    assert state["invoices"]["INV-001"]["status"] == "approved"
    assert state["payment_approvals"] == [{"invoice_id": "INV-001", "amount": 8400}]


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
