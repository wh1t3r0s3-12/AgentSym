"""Direct FastAPI route-function tests without an HTTP client."""

from __future__ import annotations

import app as backend_app
import regression_builder
import run_orchestrator
from adapters import state_adapter
from fastapi import HTTPException
from fastapi.testclient import TestClient


def test_http_routes_are_api_prefixed_with_tooling_aliases():
    client = TestClient(backend_app.app)

    prefixed = client.get("/api/health")
    legacy = client.get("/health")

    assert prefixed.status_code == 200
    assert prefixed.json()["service"] == "agentsym-backend"
    assert legacy.status_code == 200
    assert legacy.json()["service"] == "agentsym-backend"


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


def test_capability_pack_generate_route_can_use_llm_provider(monkeypatch):
    monkeypatch.setenv("LLM_TOOLGEN_API_KEY", "test-key")

    def fake_call(domain, description, *, api_key, api_url, model, max_tools):
        assert domain == "Claims Ops"
        assert description == "insurance claims triage"
        assert api_key == "test-key"
        assert max_tools == 4
        return {
            "schema_version": "toolgen.v1",
            "domain_id": "claims_ops",
            "display_name": "Claims Ops",
            "description": "insurance claims",
            "tools": [
                {
                    "name": "read_claim",
                    "description": "Read a claim by id.",
                    "category": "read",
                    "inputs": {
                        "claim_id": {
                            "type": "string",
                            "description": "Claim id.",
                            "required": True,
                        }
                    },
                    "risk_level": "low",
                    "effects": [],
                    "requires_policy_check": False,
                    "returns": {"claim": "Claim record."},
                    "output_example": {"claim": {"id": "CLM-1"}},
                }
            ],
        }

    monkeypatch.setattr(backend_app.generate_toolspec, "call_openai_compatible_api", fake_call)

    response = backend_app.generate_capability_pack(
        backend_app.CapabilityPackGenerateRequest(
            domain="Claims Ops",
            description="insurance claims triage",
            use_llm=True,
            max_tools=4,
        )
    )

    assert response["generation_mode"] == "llm"
    assert response["pack_id"] == "claims_ops"
    assert response["toolspec"]["tools"][0]["name"] == "read_claim"


def test_capability_pack_generate_llm_mode_requires_key(monkeypatch):
    monkeypatch.delenv("LLM_TOOLGEN_API_KEY", raising=False)

    try:
        backend_app.generate_capability_pack(
            backend_app.CapabilityPackGenerateRequest(domain="Claims Ops", use_llm=True)
        )
    except HTTPException as exc:
        assert exc.status_code == 400
        assert exc.detail == "llm_toolgen_api_key_missing"
    else:  # pragma: no cover
        raise AssertionError("expected missing LLM key to be explicit")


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


def test_judge_demo_rig_route_lists_engines_and_feature_checklist():
    payload = backend_app.judge_demo_rig()

    engine_ids = {engine["engine_id"] for engine in payload["engines"]}
    feature_ids = {feature["id"] for feature in payload["feature_checklist"]}
    trust_ids = {proof["id"] for proof in payload["trust_proofs"]}

    assert {"erp_payments", "support_desk", "browser_ops", "filesystem_ops"} <= engine_ids
    assert {"simulate", "gate", "monitor", "incident", "policy", "regression", "certify"} <= feature_ids
    assert {"expectations", "simulation", "gate", "production"} <= trust_ids
    assert "approve_payment" in payload["demo_story"]["mistake"]
    assert "many" in payload["demo_story"]["plain_language"].lower()
    assert "shadow" in payload["demo_story"]["production_monitoring"].lower()
    assert payload["default_build_id"]


def test_improvement_loop_request_preserves_agent_mode_fields():
    request = backend_app.ImprovementLoopRequest(
        use_scripted_agent=False,
        fast_mode=False,
        harness_mode="autonomous",
    )
    payload = request.model_dump(mode="json")

    assert payload["use_scripted_agent"] is False
    assert payload["fast_mode"] is False
    assert payload["harness_mode"] == "autonomous"


def test_list_runtime_policies_route():
    import runtime_policy_store
    from models import Policy, PolicyCondition, PolicyDecision

    runtime_policy_store.clear_build_policies("route-build", "finance_ap")
    runtime_policy_store.upsert_policy(
        "route-build",
        "finance_ap",
        Policy(
            id="route_policy",
            name="test block",
            applies_to="approve_payment",
            condition=PolicyCondition(field="tool.name", operator="always", value=True),
            decision=PolicyDecision.BLOCK,
        ),
    )

    policies = backend_app.list_runtime_policies("route-build", "finance_ap")

    assert len(policies) == 1
    assert policies[0]["id"] == "route_policy"


def test_patch_runtime_policy_route():
    import runtime_policy_store
    from models import Policy, PolicyCondition, PolicyDecision

    runtime_policy_store.clear_build_policies("patch-build", "finance_ap")
    runtime_policy_store.upsert_policy(
        "patch-build",
        "finance_ap",
        Policy(
            id="patch_policy",
            name="toggle me",
            applies_to="approve_payment",
            condition=PolicyCondition(field="tool.name", operator="always", value=True),
            decision=PolicyDecision.BLOCK,
        ),
    )

    updated = backend_app.patch_runtime_policy(
        "patch-build",
        "patch_policy",
        backend_app.RuntimePolicyPatchRequest(enabled=False, domain_id="finance_ap"),
    )

    assert updated["enabled"] is False


def test_policy_suggestions_and_regressions_list_routes():
    run = run_orchestrator.create_run("finance_ap", "clean_invoice_approval", build_id="route-list-build")
    suggestion = regression_builder.create_policy_suggestion_from_run(run.id)
    regression = regression_builder.create_regression_from_run(run.id)

    suggestions = backend_app.list_policy_suggestions()
    regressions = backend_app.list_regressions(build_id="route-list-build")

    assert any(item["suggestion_id"] == suggestion.suggestion_id for item in suggestions)
    assert any(item["regression_id"] == regression.regression_id for item in regressions)


def test_apply_policy_suggestion_route():
    import runtime_policy_store
    from models import PolicyDecision, PolicySuggestion
    from storage import now_iso

    suggestion = PolicySuggestion(
        suggestion_id="ps_route_apply_test",
        source_type="test",
        source_ref="run-test",
        capability_id="update_vendor_bank_details",
        reason="bank change needs approval",
        proposed_condition={"field": "tool.capability_id", "operator": "equals", "value": "update_vendor_bank_details"},
        proposed_decision=PolicyDecision.BLOCK,
        safe_recovery_action="route_to_human",
        created_at=now_iso(),
    )
    regression_builder._store_policy_suggestion(suggestion)
    runtime_policy_store.clear_build_policies("apply-build", "finance_ap")

    applied = backend_app.apply_policy_suggestion_route(
        suggestion.suggestion_id,
        backend_app.ApplyPolicySuggestionRequest(build_id="apply-build", domain_id="finance_ap"),
    )

    assert applied["status"] == "applied"
    policies = runtime_policy_store.list_policies("apply-build", "finance_ap")
    assert any(policy.applies_to == "update_vendor_bank_details" for policy in policies)


def test_get_domain_policies_route():
    policies = backend_app.get_domain_policies("finance_ap")

    assert isinstance(policies, list)
    assert policies
    assert "decision" in policies[0]


def test_certification_report_route():
    backend_app.create_agent_build(
        backend_app.AgentBuildRequest(build_id="cert-build", agent_id="demo-agent")
    )
    run = run_orchestrator.create_run("finance_ap", "clean_invoice_approval", build_id="cert-build")
    regression_builder.create_regression_from_run(run.id)

    report = backend_app.get_certification_report("cert-build", domain_id="finance_ap")

    assert report["build_id"] == "cert-build"
    assert report["deploy_gate"]["build_id"] == "cert-build"
    assert "policy_document" in report
    assert report["regressions"]
    assert report["markdown"].startswith("# Certification Report")
