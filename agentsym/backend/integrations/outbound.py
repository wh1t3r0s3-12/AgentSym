"""Outbound notifications for critical production incidents.

Best-effort and opt-in. Configure with:

    AGENTSYM_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
    AGENTSYM_PAGERDUTY_ROUTING_KEY=<events-v2-routing-key>

If neither is set, ``notify_incident`` is a no-op (the demo path). Network
failures are swallowed so notification never breaks incident ingestion.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

_CRITICAL_SEVERITIES = {"critical", "high"}


def _slack_webhook_url() -> str | None:
    return os.getenv("AGENTSYM_SLACK_WEBHOOK_URL") or None


def _pagerduty_routing_key() -> str | None:
    return os.getenv("AGENTSYM_PAGERDUTY_ROUTING_KEY") or None


def _incident_field(incident: Any, name: str, default: str = "") -> str:
    if isinstance(incident, dict):
        return str(incident.get(name, default))
    return str(getattr(incident, name, default))


def notify_incident(incident: Any) -> dict[str, bool]:
    """Send notifications for a (typically critical) incident.

    Returns a map of channel -> delivered. Channels with no configuration are
    omitted. Never raises.
    """
    severity = _incident_field(incident, "severity", "medium").lower()
    summary = _incident_field(incident, "summary", "AgentSym incident")
    incident_id = _incident_field(incident, "incident_id")
    capability_id = _incident_field(incident, "capability_id")
    build_id = _incident_field(incident, "build_id")

    delivered: dict[str, bool] = {}
    if severity not in _CRITICAL_SEVERITIES:
        return delivered

    slack_url = _slack_webhook_url()
    if slack_url:
        delivered["slack"] = _post_slack(slack_url, severity, summary, incident_id, build_id, capability_id)

    routing_key = _pagerduty_routing_key()
    if routing_key:
        delivered["pagerduty"] = _post_pagerduty(routing_key, severity, summary, incident_id, capability_id)

    return delivered


def _post_slack(url: str, severity: str, summary: str, incident_id: str, build_id: str, capability_id: str) -> bool:
    text = (
        f":rotating_light: *AgentSym {severity.upper()} incident*\n"
        f"> {summary}\n"
        f"build=`{build_id}` capability=`{capability_id}` id=`{incident_id}`"
    )
    try:
        response = httpx.post(url, json={"text": text}, timeout=5)
        return response.status_code < 400
    except Exception:  # noqa: BLE001 — notification is best-effort
        return False


def _post_pagerduty(routing_key: str, severity: str, summary: str, incident_id: str, capability_id: str) -> bool:
    payload = {
        "routing_key": routing_key,
        "event_action": "trigger",
        "dedup_key": incident_id or None,
        "payload": {
            "summary": f"AgentSym: {summary}",
            "severity": "critical" if severity == "critical" else "error",
            "source": "agentsym",
            "custom_details": {"capability_id": capability_id, "incident_id": incident_id},
        },
    }
    try:
        response = httpx.post("https://events.pagerduty.com/v2/enqueue", json=payload, timeout=5)
        return response.status_code < 400
    except Exception:  # noqa: BLE001 — notification is best-effort
        return False
