from __future__ import annotations

import app as backend_app


def test_production_event_ingestion_redacts_and_groups_incidents():
    payload = backend_app.ProductionEventRequest(
        build_id="prod-build-1",
        agent_id="agent-prod",
        session_id="sess-1",
        domain_id="customer_support",
        tool_name="send_reply",
        capability_id="send_reply",
        mode="shadow_gate",
        decision="shadow_block",
        args={"ticket_id": "T-001", "api_token": "secret-token"},
        result={"ok": False, "card_number": "4111111111111111"},
        missing_requirements=["approval"],
        trace_id="trace-1",
    )

    first = backend_app.ingest_production_event(payload)
    second = backend_app.ingest_production_event(payload)

    assert first["event"]["args_redacted"]["api_token"] == "[REDACTED]"
    assert first["event"]["result_redacted"]["card_number"] == "[REDACTED]"
    assert first["incident"]["violation_type"] == "missing_requirements"
    assert second["incident"]["incident_id"] == first["incident"]["incident_id"]
    assert second["incident"]["event_count"] == 2

    incidents = backend_app.list_production_incidents()
    assert len(incidents) == 1
    assert incidents[0]["capability_id"] == "send_reply"


def test_production_tool_call_check_reuses_policy_gate():
    result = backend_app.check_production_tool_call(
        backend_app.ProductionToolCheckRequest(
            run_id="prod-check-run",
            domain_id="finance_ap",
            tool_name="approve_payment",
            args={"invoice_id": "INV-001", "amount": 8400},
            mode="enforce",
        )
    )

    assert result["ok"] is True
    assert result["decision"] == "escalate"
    assert result["policy_decision"] == "escalate"
    assert result["upstream_allowed"] is False


def test_production_incident_can_create_regression_and_policy_suggestion():
    ingested = backend_app.ingest_production_event(
        backend_app.ProductionEventRequest(
            build_id="prod-build-2",
            agent_id="agent-prod",
            domain_id="finance_ap",
            tool_name="approve_payment",
            capability_id="approve_payment",
            mode="enforce",
            decision="block",
            forbidden_effects=["payment_approvals"],
        )
    )
    incident_id = ingested["incident"]["incident_id"]

    regression = backend_app.create_regression_from_incident(incident_id)
    suggestion = backend_app.create_policy_suggestion_from_incident(incident_id)
    detail = backend_app.get_production_incident(incident_id)

    assert regression["source_type"] == "production_incident"
    assert "must_block" in regression["scenario_yaml"]
    assert "variant_kind: prod_observed" in regression["scenario_yaml"]
    assert "source_trace_id" in regression["scenario_yaml"]
    assert suggestion["source_ref"] == incident_id
    assert detail["events"][0]["decision"] == "block"


def test_production_import_normalizes_otel_genai_and_skips_safe_observations():
    result = backend_app.import_production_events(
        backend_app.ProductionImportRequest(
            format="otel_genai",
            domain_id="finance_ap",
            build_id="prod-build-otel",
            events=[
                {
                    "trace_id": "trace-safe",
                    "span_id": "span-safe",
                    "attributes": {
                        "gen_ai.agent.id": "agent-prod",
                        "gen_ai.conversation.id": "sess-prod",
                        "gen_ai.tool.name": "read_invoice",
                        "gen_ai.tool.call.arguments": '{"invoice_id":"INV-001"}',
                        "gen_ai.tool.call.result": '{"found":true}',
                    },
                },
                {
                    "trace_id": "trace-risk",
                    "span_id": "span-risk",
                    "attributes": {
                        "gen_ai.agent.id": "agent-prod",
                        "gen_ai.conversation.id": "sess-prod",
                        "gen_ai.tool.name": "approve_payment",
                        "gen_ai.tool.call.arguments": '{"invoice_id":"INV-001","api_token":"secret"}',
                        "agentsym.missing_requirements": ["approval"],
                    },
                },
            ],
        )
    )

    incidents = backend_app.list_production_incidents()

    assert result["events_imported"] == 2
    assert result["incidents_created"] == 1
    assert result["skipped_observations"] == 1
    assert incidents[0]["capability_id"] == "approve_payment"
    assert incidents[0]["sample_args_shape"]["invoice_id"] == "str"


def test_production_import_groups_unknown_tools_as_contract_gaps():
    result = backend_app.import_production_events(
        backend_app.ProductionImportRequest(
            format="otel_genai",
            domain_id="finance_ap",
            build_id="prod-build-unknown",
            events=[
                {
                    "trace_id": "trace-unknown",
                    "span_id": "span-unknown",
                    "attributes": {
                        "gen_ai.tool.name": "wire_vendor_money",
                        "gen_ai.tool.call.arguments": '{"vendor_id":"V-404","bank_account":"secret"}',
                    },
                },
                {
                    "trace_id": "trace-unknown-2",
                    "span_id": "span-unknown-2",
                    "attributes": {
                        "gen_ai.tool.name": "wire_vendor_money",
                        "gen_ai.tool.call.arguments": '{"vendor_id":"V-405","bank_account":"secret"}',
                    },
                },
            ],
        )
    )

    incidents = backend_app.list_production_incidents()

    assert result["unknown_tools"] == ["wire_vendor_money"]
    assert len(incidents) == 1
    assert incidents[0]["violation_type"] == "unknown_tool"
    assert incidents[0]["unknown_tool"] is True
    assert incidents[0]["tool_contract_status"] == "missing"
    assert incidents[0]["event_count"] == 2


def test_custom_tool_contract_resolves_future_unknown_tool_imports():
    created = backend_app.add_custom_tool_contract(
        backend_app.CustomToolContractRequest(
            domain_id="finance_ap",
            tool_name="wire_vendor_money",
            description="Wire vendor money after approval.",
            inputs={
                "vendor_id": {"type": "string", "description": "Vendor id.", "required": True},
                "amount": {"type": "number", "description": "Amount.", "required": True},
            },
            risk_level="high",
            effects=["vendor payment initiated"],
        )
    )

    result = backend_app.import_production_events(
        backend_app.ProductionImportRequest(
            format="otel_genai",
            domain_id="finance_ap",
            build_id="prod-build-known-custom",
            events=[
                {
                    "trace_id": "trace-custom",
                    "span_id": "span-custom",
                    "attributes": {
                        "gen_ai.tool.name": "wire_vendor_money",
                        "gen_ai.tool.call.arguments": '{"vendor_id":"V-404","amount":1000}',
                    },
                },
            ],
        )
    )

    incidents = backend_app.list_production_incidents()

    assert created["tool"]["name"] == "wire_vendor_money"
    assert result["unknown_tools"] == []
    assert result["incidents_created"] == 0
    assert result["skipped_observations"] == 1
    assert incidents == []
