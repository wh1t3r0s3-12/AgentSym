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
    assert suggestion["source_ref"] == incident_id
    assert detail["events"][0]["decision"] == "block"
