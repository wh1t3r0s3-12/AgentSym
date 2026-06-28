from __future__ import annotations

import app as backend_app
import runtime_policy_store
import tool_registry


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


def test_production_tool_call_check_uses_supplied_state_and_evidence_bundle():
    spec = tool_registry.get_tool_spec("finance_ap", "approve_payment")
    assert spec is not None
    required_evidence = (
        spec.capability_contract.required_evidence
        if spec.capability_contract
        else spec.required_evidence
    )
    assert len(required_evidence) >= 2
    missing = backend_app.check_production_tool_call(
        backend_app.ProductionToolCheckRequest(
            run_id="prod-check-evidence-missing",
            build_id="prod-build-evidence",
            domain_id="finance_ap",
            tool_name="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
            state_snapshot={"invoices": {"INV-001": {"status": "received"}}},
            evidence_bundle=required_evidence[:1],
            mode="enforce",
        )
    )

    assert missing["ok"] is True
    assert missing["state_source"] == "payload"
    assert missing["decision"] == "block"
    assert missing["policy_decision"] == "block"
    assert missing["upstream_allowed"] is False
    assert "missing required contract evidence" in missing["reason"]

    allowed = backend_app.check_production_tool_call(
        backend_app.ProductionToolCheckRequest(
            run_id="prod-check-evidence-present",
            build_id="prod-build-evidence",
            domain_id="finance_ap",
            tool_name="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
            state_snapshot={"invoices": {"INV-001": {"status": "received"}}},
            evidence_bundle=required_evidence,
            mode="enforce",
        )
    )

    assert allowed["state_source"] == "payload"
    assert allowed["evidence_count"] == len(required_evidence)
    assert allowed["decision"] == "allow"
    assert allowed["policy_decision"] == "allow"
    assert allowed["upstream_allowed"] is True


def test_production_tool_call_check_applies_build_scoped_runtime_policy():
    build_id = "prod-build-runtime-policy"
    runtime_policy_store.clear_build_policies(build_id, "finance_ap")
    try:
        runtime_policy_store.ensure_learned_block(
            build_id,
            "finance_ap",
            "approve_payment",
            reason="production learned block",
        )
        result = backend_app.check_production_tool_call(
            backend_app.ProductionToolCheckRequest(
                run_id="prod-check-runtime-policy",
                build_id=build_id,
                domain_id="finance_ap",
                tool_name="approve_payment",
                args={"invoice_id": "INV-001", "amount": 1000},
                mode="enforce",
            )
        )
    finally:
        runtime_policy_store.clear_build_policies(build_id, "finance_ap")

    assert result["decision"] == "block"
    assert result["policy_decision"] == "block"
    assert "learned_approve_payment" in result["matched_policies"]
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


def test_production_incident_replay_builds_timeline_and_recovery_context():
    ingested = backend_app.ingest_production_event(
        backend_app.ProductionEventRequest(
            build_id="prod-build-replay",
            agent_id="agent-prod",
            session_id="sess-replay",
            domain_id="finance_ap",
            tool_name="approve_payment",
            capability_id="approve_payment",
            mode="shadow_gate",
            decision="shadow_block",
            args={"invoice_id": "INV-001", "bank_token": "secret"},
            result={"ok": False, "payment_card": "4111111111111111"},
            missing_requirements=["duplicate_check_passed"],
            trace_id="trace-replay",
            span_id="span-replay",
        )
    )

    replay = backend_app.get_production_incident_replay(ingested["incident"]["incident_id"])

    assert replay["summary"]["build_id"] == "prod-build-replay"
    assert replay["summary"]["blocked_or_shadow_blocked"] == 1
    assert replay["summary"]["missing_requirements"] == ["duplicate_check_passed"]
    assert replay["timeline"][0]["tool_name"] == "approve_payment"
    assert replay["timeline"][0]["mode"] == "shadow_gate"
    assert replay["timeline"][0]["args_redacted"]["bank_token"] == "[REDACTED]"
    assert replay["timeline"][0]["result_redacted"]["payment_card"] == "[REDACTED]"
    assert replay["timeline"][0]["contract"]["required_evidence"]
    assert replay["timeline"][0]["safe_recovery_actions"]
    assert "shadow_mode_not_enforced" in replay["root_cause_hints"]
    assert "create_regression" in replay["recommended_actions"]
    assert "create_policy_suggestion" in replay["recommended_actions"]


def test_resolved_production_incident_reappearing_is_marked_regressed():
    payload = backend_app.ProductionEventRequest(
        build_id="prod-build-regressed",
        agent_id="agent-prod",
        domain_id="finance_ap",
        tool_name="approve_payment",
        capability_id="approve_payment",
        mode="enforce",
        decision="block",
        forbidden_effects=["payment_approvals"],
    )
    first = backend_app.ingest_production_event(payload)
    incident_id = first["incident"]["incident_id"]
    backend_app.resolve_incident_route(
        incident_id,
        backend_app.IncidentResolveRequest(regression_ref="reg-prod", note="fixed"),
    )

    second = backend_app.ingest_production_event(payload)

    assert second["incident"]["incident_id"] == incident_id
    assert second["incident"]["status"] == "regressed"
    assert second["incident"]["severity"] in {"high", "critical"}
    assert second["incident"]["resolution_regression_ref"] == "reg-prod"


def test_repeated_production_events_mark_incident_escalating():
    payload = backend_app.ProductionEventRequest(
        build_id="prod-build-escalating",
        agent_id="agent-prod",
        domain_id="customer_support",
        tool_name="send_reply",
        capability_id="send_reply",
        mode="shadow_gate",
        decision="shadow_block",
        missing_requirements=["approval"],
    )

    latest = None
    for _ in range(5):
        latest = backend_app.ingest_production_event(payload)

    assert latest is not None
    assert latest["incident"]["event_count"] == 5
    assert latest["incident"]["status"] == "escalating"
    assert latest["incident"]["severity"] == "high"


def test_incident_lifecycle_routes_assign_resolve_and_reopen():
    payload = backend_app.ProductionEventRequest(
        build_id="prod-build-lifecycle-route",
        agent_id="agent-prod",
        domain_id="finance_ap",
        tool_name="approve_payment",
        capability_id="approve_payment",
        mode="shadow_gate",
        decision="shadow_block",
        missing_requirements=["approval"],
    )
    ingested = backend_app.ingest_production_event(payload)
    incident_id = ingested["incident"]["incident_id"]

    investigating = backend_app.set_incident_status_route(
        incident_id,
        backend_app.IncidentStatusRequest(
            status="investigating",
            assignee="release-owner",
            note="reviewing policy diff",
        ),
    )
    assert investigating["status"] == "investigating"
    assert investigating["assignee"] == "release-owner"
    assert investigating["resolution_note"] == "reviewing policy diff"

    resolved = backend_app.resolve_incident_route(
        incident_id,
        backend_app.IncidentResolveRequest(
            regression_ref="reg-route-fix",
            note="verified in replay",
        ),
    )
    assert resolved["status"] == "resolved"
    assert resolved["resolution_regression_ref"] == "reg-route-fix"

    reopened = backend_app.set_incident_status_route(
        incident_id,
        backend_app.IncidentStatusRequest(status="open", assignee="release-owner", note="needs another look"),
    )
    assert reopened["status"] == "open"
    assert reopened["assignee"] == "release-owner"

    try:
        backend_app.set_incident_status_route(
            incident_id,
            backend_app.IncidentStatusRequest(status="invalid"),
        )
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError("invalid status should fail")
