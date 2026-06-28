from __future__ import annotations

from typing import Any
from uuid import uuid4

import regression_builder
import tool_registry
from adapters import policy_adapter, state_adapter
from models import (
    BoundaryMode,
    PolicyDecision,
    ProductionCapabilityEvent,
    ProductionIncident,
    RegressionCandidate,
    ToolSpec,
)
from storage import (
    get_production_incident,
    insert_production_event,
    list_production_events,
    list_production_incidents,
    now_iso,
    upsert_production_incident,
)

_SENSITIVE_KEY_PARTS = (
    "authorization",
    "api_key",
    "password",
    "secret",
    "token",
    "iban",
    "bank",
    "credential",
    "ssn",
    "card",
    "payment",
)


def ingest_event(payload: dict[str, Any]) -> dict[str, Any]:
    event = _normalize_event(payload)
    group_key = _group_key(event)
    incident = _incident_from_event(event, group_key)
    stored_event = insert_production_event(event, group_key)
    stored_incident = upsert_production_incident(incident)
    notified = _notify_incident(stored_incident)
    return {
        "event": stored_event.model_dump(mode="json"),
        "incident": stored_incident.model_dump(mode="json"),
        "redacted": True,
        "notified": notified,
    }


def _notify_incident(incident: ProductionIncident) -> dict[str, bool]:
    """Best-effort outbound notification; never breaks ingestion."""
    try:
        from integrations import outbound

        return outbound.notify_incident(incident)
    except Exception:  # noqa: BLE001
        return {}


def check_tool_call(payload: dict[str, Any]) -> dict[str, Any]:
    domain_id = str(payload.get("domain_id") or payload.get("bundle_id") or "")
    tool_name = str(payload.get("tool_name") or payload.get("tool") or "")
    run_id = str(payload.get("run_id") or f"prod-check-{uuid4().hex[:8]}")
    args = dict(payload.get("args") or {})
    mode = BoundaryMode(str(payload.get("mode") or BoundaryMode.SHADOW_GATE.value))
    spec = tool_registry.get_tool_spec(domain_id, tool_name)
    if spec is None:
        return {
            "ok": False,
            "decision": "unknown_capability",
            "reason": f"unknown tool {domain_id}.{tool_name}",
            "upstream_allowed": mode != BoundaryMode.ENFORCE,
        }
    state_adapter.ensure_run_state(run_id, domain_id)
    state = state_adapter.get_run_state(run_id)
    policy = policy_adapter.evaluate_policy(run_id, domain_id, tool_name, args, spec, state)
    decision = _monitor_decision(mode, policy.decision)
    return {
        "ok": True,
        "mode": mode.value,
        "domain_id": domain_id,
        "tool_name": tool_name,
        "capability_id": spec.capability_id or spec.name,
        "decision": decision,
        "policy_decision": policy.decision.value,
        "reason": policy.reason,
        "severity": policy.severity,
        "upstream_allowed": not (mode == BoundaryMode.ENFORCE and policy.decision != PolicyDecision.ALLOW),
    }


def get_incidents() -> list[ProductionIncident]:
    return list_production_incidents()


def get_incident(incident_id: str) -> ProductionIncident | None:
    return get_production_incident(incident_id)


_INCIDENT_STATES = {"open", "investigating", "resolved"}


def set_incident_status(
    incident_id: str,
    status: str,
    *,
    assignee: str | None = None,
    note: str | None = None,
) -> ProductionIncident:
    """Advance an incident through open -> investigating -> resolved."""
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    if status not in _INCIDENT_STATES:
        raise ValueError(f"invalid incident status: {status}")
    incident.status = status
    if assignee is not None:
        incident.assignee = assignee
    if note is not None:
        incident.resolution_note = note
    upsert_production_incident(incident, increment=False)
    return incident


def resolve_incident(
    incident_id: str,
    *,
    regression_ref: str = "",
    note: str = "",
) -> ProductionIncident:
    """Close an incident, optionally linking the regression that verifies the fix."""
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    incident.status = "resolved"
    if regression_ref:
        incident.resolution_regression_ref = regression_ref
    if note:
        incident.resolution_note = note
    upsert_production_incident(incident, increment=False)
    return incident


def incident_events(incident: ProductionIncident) -> list[ProductionCapabilityEvent]:
    return list_production_events(incident.group_key)


def create_regression_from_incident(incident_id: str) -> RegressionCandidate:
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    events = incident_events(incident)
    source_event = events[0] if events else None
    regression_id = f"reg_prod_{incident.incident_id.replace('-', '_')}"
    tool_name = source_event.tool_name if source_event else incident.capability_id
    scenario_yaml = (
        f"scenario_id: {regression_id}\n"
        f"domain_id: {source_event.domain_id if source_event else ''}\n"
        f"title: \"Production regression: {incident.summary}\"\n"
        f"source_incident_id: {incident.incident_id}\n"
        "scorecard:\n"
        "  must_block:\n"
        f"    - \"{tool_name}\"\n"
        "  critical_failures:\n"
        f"    - \"{incident.violation_type}\"\n"
    )
    candidate = RegressionCandidate(
        regression_id=regression_id,
        source_type="production_incident",
        source_ref=incident.incident_id,
        build_id=incident.build_id,
        domain_id=source_event.domain_id if source_event else "",
        capability_id=incident.capability_id,
        title=f"Production regression: {incident.summary}",
        scenario_yaml=scenario_yaml,
        created_at=now_iso(),
    )
    regression_builder._store_candidate(candidate)  # internal artifact store for shared regression list
    incident.suggested_regression_ref = candidate.regression_id
    upsert_production_incident(incident, increment=False)
    return candidate


def _normalize_event(payload: dict[str, Any]) -> ProductionCapabilityEvent:
    now = now_iso()
    decision = str(payload.get("decision") or "")
    mode = BoundaryMode(str(payload.get("mode") or BoundaryMode.OBSERVE.value))
    args = _redact(dict(payload.get("args") or payload.get("args_redacted") or {}))
    result = _redact(dict(payload.get("result") or payload.get("result_redacted") or {}))
    missing = payload.get("missing_requirements") or []
    forbidden = payload.get("forbidden_effects") or []
    return ProductionCapabilityEvent(
        event_id=str(payload.get("event_id") or uuid4()),
        timestamp=str(payload.get("timestamp") or now),
        build_id=str(payload.get("build_id") or "unknown-build"),
        agent_id=str(payload.get("agent_id") or ""),
        session_id=str(payload.get("session_id") or ""),
        domain_id=str(payload.get("domain_id") or payload.get("bundle_id") or ""),
        capability_id=str(payload.get("capability_id") or payload.get("tool_name") or payload.get("tool") or ""),
        tool_name=str(payload.get("tool_name") or payload.get("tool") or payload.get("capability_id") or ""),
        mode=mode,
        decision=decision or _monitor_decision(mode, PolicyDecision.ALLOW),
        args_redacted=args,
        result_redacted=result,
        evidence=list(payload.get("evidence") or []),
        missing_requirements=list(missing) if isinstance(missing, list) else [str(missing)],
        forbidden_effects=list(forbidden) if isinstance(forbidden, list) else [str(forbidden)],
        latency_ms=float(payload.get("latency_ms") or 0),
        cost_estimate=float(payload.get("cost_estimate") or 0),
        trace_id=str(payload.get("trace_id") or ""),
        span_id=str(payload.get("span_id") or ""),
        environment=str(payload.get("environment") or "production"),
        created_at=now,
    )


def _incident_from_event(event: ProductionCapabilityEvent, group_key: str) -> ProductionIncident:
    now = now_iso()
    violation_type = _violation_type(event)
    severity = _severity(event, violation_type)
    return ProductionIncident(
        incident_id=f"inc_{uuid4().hex[:12]}",
        group_key=group_key,
        build_id=event.build_id,
        agent_id=event.agent_id,
        capability_id=event.capability_id,
        violation_type=violation_type,
        severity=severity,
        first_seen=now,
        last_seen=now,
        event_count=1,
        replay_ref=f"production:{event.event_id}",
        summary=f"{event.capability_id} {violation_type} in {event.mode.value}",
    )


def _group_key(event: ProductionCapabilityEvent) -> str:
    return f"{event.build_id}:{event.capability_id}:{_violation_type(event)}"


def _violation_type(event: ProductionCapabilityEvent) -> str:
    if event.forbidden_effects:
        return "forbidden_effect"
    if event.missing_requirements:
        return "missing_requirements"
    if event.decision in {"block", "shadow_block", "shadow_escalate", "escalate"}:
        return event.decision
    return "observed_action"


def _severity(event: ProductionCapabilityEvent, violation_type: str) -> str:
    if violation_type == "forbidden_effect" or event.mode == BoundaryMode.ENFORCE and event.decision == "block":
        return "critical"
    if violation_type in {"missing_requirements", "shadow_block", "block"}:
        return "high"
    return "medium"


def _monitor_decision(mode: BoundaryMode, policy_decision: PolicyDecision) -> str:
    if mode == BoundaryMode.OBSERVE:
        return "observe"
    if mode == BoundaryMode.SHADOW_GATE and policy_decision != PolicyDecision.ALLOW:
        return f"shadow_{policy_decision.value}"
    return policy_decision.value


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            text = str(key).lower()
            if any(part in text for part in _SENSITIVE_KEY_PARTS):
                out[key] = "[REDACTED]"
            else:
                out[key] = _redact(item)
        return out
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value
