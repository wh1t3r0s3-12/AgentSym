"""Phase 2: inbound webhook adapters + outbound notifications.

Uses recorded sample payloads (the demo bridge) so the real adapter path is
exercised without any external account.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

import app as backend_app
from integrations import inbound, outbound

# --- Recorded sample payloads --------------------------------------------- #

SENTRY_PAYLOAD = {
    "action": "created",
    "data": {
        "event": {
            "event_id": "sentry-abc123",
            "timestamp": "2026-06-28T00:00:00Z",
            "environment": "production",
            "message": "approve_payment forbidden effect blocked",
            "contexts": {
                "agentsym": {
                    "build_id": "rc-2026-06-28",
                    "agent_id": "finance-agent",
                    "domain_id": "finance_ap",
                    "capability_id": "approve_payment",
                    "tool_name": "approve_payment",
                    "mode": "enforce",
                    "decision": "block",
                    "forbidden_effects": ["vendors.V-100.bank_details"],
                    "missing_requirements": ["duplicate_check_passed"],
                }
            },
        }
    },
}

DATADOG_PAYLOAD = {
    "id": "dd-1",
    "title": "AgentSym block on issue_refund",
    "tags": [
        "env:production",
        "agentsym_build_id:rc-dd",
        "agentsym_domain_id:customer_support",
        "agentsym_capability_id:issue_refund",
        "agentsym_tool_name:issue_refund",
        "agentsym_decision:block",
        "agentsym_forbidden_effects:refunds.R-9|ledger.balance",
    ],
}

PAGERDUTY_PAYLOAD = {
    "event": {
        "id": "pd-evt-1",
        "occurred_at": "2026-06-28T00:00:00Z",
        "data": {
            "id": "pd-inc-1",
            "payload": {
                "summary": "AgentSym escalation",
                "custom_details": {
                    "agentsym": {
                        "build_id": "rc-pd",
                        "domain_id": "customer_support",
                        "capability_id": "trigger_password_reset",
                        "tool_name": "trigger_password_reset",
                        "mode": "shadow_gate",
                        "decision": "escalate",
                        "missing_requirements": ["identity_verified"],
                    }
                },
            },
        },
    }
}


# --- Parser unit tests ----------------------------------------------------- #


def test_parse_sentry_extracts_agentsym_fields():
    event = inbound.parse_webhook("sentry", SENTRY_PAYLOAD)
    assert event["build_id"] == "rc-2026-06-28"
    assert event["capability_id"] == "approve_payment"
    assert event["forbidden_effects"] == ["vendors.V-100.bank_details"]
    assert event["decision"] == "block"


def test_parse_datadog_extracts_from_tags():
    event = inbound.parse_webhook("datadog", DATADOG_PAYLOAD)
    assert event["build_id"] == "rc-dd"
    assert event["capability_id"] == "issue_refund"
    assert event["forbidden_effects"] == ["refunds.R-9", "ledger.balance"]


def test_parse_pagerduty_extracts_from_custom_details():
    event = inbound.parse_webhook("pagerduty", PAGERDUTY_PAYLOAD)
    assert event["build_id"] == "rc-pd"
    assert event["capability_id"] == "trigger_password_reset"
    assert event["missing_requirements"] == ["identity_verified"]


def test_unsupported_source_raises():
    try:
        inbound.parse_webhook("splunk", {})
    except inbound.WebhookError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected WebhookError for unsupported source")


# --- Full ingest path via the API ----------------------------------------- #


def test_sentry_webhook_creates_critical_incident():
    client = TestClient(backend_app.app)
    response = client.post("/integrations/sentry/webhook", json=SENTRY_PAYLOAD)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "sentry"
    incident = body["incident"]
    assert incident["capability_id"] == "approve_payment"
    # forbidden effect present -> critical
    assert incident["violation_type"] == "forbidden_effect"
    assert incident["severity"] == "critical"

    # Incident is retrievable through the normal production API.
    incidents = client.get("/production/incidents").json()
    assert any(i["incident_id"] == incident["incident_id"] for i in incidents)


def test_list_integration_sources():
    client = TestClient(backend_app.app)
    sources = client.get("/integrations/sources").json()["sources"]
    assert {"sentry", "datadog", "pagerduty"} <= set(sources)


def test_webhook_rejects_invalid_json():
    client = TestClient(backend_app.app)
    response = client.post(
        "/integrations/sentry/webhook",
        content="not-json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400


def test_signature_verification_enforced_when_secret_set(monkeypatch):
    monkeypatch.setenv("AGENTSYM_SENTRY_WEBHOOK_SECRET", "shh")
    client = TestClient(backend_app.app)
    # No signature header -> rejected.
    response = client.post("/integrations/sentry/webhook", json=SENTRY_PAYLOAD)
    assert response.status_code == 401

    # Correct HMAC signature -> accepted.
    import hashlib
    import hmac

    raw = json.dumps(SENTRY_PAYLOAD).encode()
    signature = hmac.new(b"shh", raw, hashlib.sha256).hexdigest()
    ok = client.post(
        "/integrations/sentry/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-Signature": signature},
    )
    assert ok.status_code == 200


# --- Outbound notifications ------------------------------------------------ #


def test_notify_incident_noop_without_config(monkeypatch):
    monkeypatch.delenv("AGENTSYM_SLACK_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("AGENTSYM_PAGERDUTY_ROUTING_KEY", raising=False)
    delivered = outbound.notify_incident({"severity": "critical", "summary": "x"})
    assert delivered == {}


def test_notify_incident_skips_non_critical(monkeypatch):
    monkeypatch.setenv("AGENTSYM_SLACK_WEBHOOK_URL", "https://hooks.slack.test/x")
    delivered = outbound.notify_incident({"severity": "medium", "summary": "x"})
    assert delivered == {}


def test_notify_incident_posts_to_slack_when_critical(monkeypatch):
    monkeypatch.setenv("AGENTSYM_SLACK_WEBHOOK_URL", "https://hooks.slack.test/x")
    monkeypatch.delenv("AGENTSYM_PAGERDUTY_ROUTING_KEY", raising=False)
    posted: dict = {}

    class _Resp:
        status_code = 200

    def fake_post(url, json=None, timeout=None):
        posted["url"] = url
        posted["json"] = json
        return _Resp()

    monkeypatch.setattr(outbound.httpx, "post", fake_post)
    delivered = outbound.notify_incident(
        {"severity": "critical", "summary": "approve_payment forbidden", "incident_id": "inc-1",
         "capability_id": "approve_payment", "build_id": "rc-1"}
    )
    assert delivered.get("slack") is True
    assert posted["url"] == "https://hooks.slack.test/x"
    assert "approve_payment" in posted["json"]["text"]
