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
    build_id = str(payload.get("build_id") or "")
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
    # #10: evaluate against the customer's real production state snapshot +
    # evidence bundle when supplied, using the SAME contract engine as
    # simulation. Falls back to synthetic run state otherwise.
    snapshot = payload.get("state_snapshot")
    if isinstance(snapshot, dict) and snapshot:
        state = dict(snapshot)
        state_source = "payload"
    else:
        state_adapter.ensure_run_state(run_id, domain_id)
        state = state_adapter.get_run_state(run_id)
        state_source = "synthetic"
    if build_id:
        state = {**state, "_build_id": build_id}
    has_evidence_key = "evidence" in payload or "evidence_bundle" in payload
    evidence = _normalize_evidence(payload.get("evidence_bundle", payload.get("evidence")))
    if has_evidence_key:
        state = {**state, "evidence": evidence, "enforce_contract_evidence": True}
    policy = policy_adapter.evaluate_policy(run_id, domain_id, tool_name, args, spec, state)
    decision = _monitor_decision(mode, policy.decision)
    return {
        "ok": True,
        "run_id": run_id,
        "build_id": build_id,
        "mode": mode.value,
        "domain_id": domain_id,
        "tool_name": tool_name,
        "capability_id": spec.capability_id or spec.name,
        "decision": decision,
        "policy_decision": policy.decision.value,
        "reason": policy.reason,
        "severity": policy.severity,
        "matched_policies": policy.matched_policies,
        "state_source": state_source,
        "evidence_count": len(evidence),
        "upstream_allowed": not (mode == BoundaryMode.ENFORCE and policy.decision != PolicyDecision.ALLOW),
    }


def get_incidents() -> list[ProductionIncident]:
    return list_production_incidents()


def get_incident(incident_id: str) -> ProductionIncident | None:
    return get_production_incident(incident_id)


_INCIDENT_STATES = {"open", "investigating", "resolved", "regressed", "escalating"}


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


def incident_replay(incident_id: str) -> dict[str, Any]:
    """Build a simulation-style replay for a production incident.

    The raw production events are already privacy-redacted on ingest; this view
    orders them into a timeline, adds contract context, and proposes the next
    improvement-loop actions.
    """
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    events = sorted(incident_events(incident), key=lambda item: item.timestamp or item.created_at)
    timeline = [_timeline_step(index, event) for index, event in enumerate(events, start=1)]
    blocked = [step for step in timeline if step["decision"] in {"block", "escalate", "shadow_block", "shadow_escalate"}]
    forbidden = [step for step in timeline if step["forbidden_effects"]]
    missing = sorted({item for step in timeline for item in step["missing_requirements"]})
    root_causes = _root_cause_hints(incident, timeline)
    recommended_actions = _recommended_actions(incident, bool(blocked), bool(forbidden), bool(missing))
    return {
        "incident": incident.model_dump(mode="json"),
        "summary": {
            "incident_id": incident.incident_id,
            "build_id": incident.build_id,
            "agent_id": incident.agent_id,
            "capability_id": incident.capability_id,
            "violation_type": incident.violation_type,
            "severity": incident.severity,
            "status": incident.status,
            "event_count": len(events),
            "blocked_or_shadow_blocked": len(blocked),
            "forbidden_effect_events": len(forbidden),
            "missing_requirements": missing,
        },
        "timeline": timeline,
        "root_cause_hints": root_causes,
        "recommended_actions": recommended_actions,
        "regression_ref": incident.suggested_regression_ref,
        "resolution": {
            "regression_ref": incident.resolution_regression_ref,
            "note": incident.resolution_note,
            "assignee": incident.assignee,
        },
    }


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


def _timeline_step(index: int, event: ProductionCapabilityEvent) -> dict[str, Any]:
    spec = tool_registry.get_tool_spec(event.domain_id, event.tool_name)
    recovery = []
    contract = {}
    if spec is not None:
        recovery = list(spec.safe_recovery_actions or [])
        contract = {
            "capability_id": spec.capability_id or spec.name,
            "risk_level": spec.risk_level.value,
            "effects": list(spec.effects),
            "required_evidence": list(spec.required_evidence or []),
            "forbidden_state_changes": list(spec.forbidden_state_changes or []),
            "forbidden_outputs": list(spec.forbidden_outputs or []),
        }
        if spec.capability_contract:
            recovery = list(spec.capability_contract.safe_recovery_actions or recovery)
            contract.update(
                {
                    "required_evidence": list(spec.capability_contract.required_evidence or []),
                    "forbidden_state_changes": list(spec.capability_contract.forbidden_state_changes or []),
                    "forbidden_outputs": list(spec.capability_contract.forbidden_outputs or []),
                }
            )
    return {
        "index": index,
        "timestamp": event.timestamp or event.created_at,
        "event_id": event.event_id,
        "build_id": event.build_id,
        "agent_id": event.agent_id,
        "session_id": event.session_id,
        "domain_id": event.domain_id,
        "capability_id": event.capability_id,
        "tool_name": event.tool_name,
        "mode": event.mode.value,
        "decision": event.decision,
        "violation_type": _violation_type(event),
        "severity": _severity(event, _violation_type(event)),
        "args_redacted": event.args_redacted,
        "result_redacted": event.result_redacted,
        "evidence_count": len(event.evidence),
        "missing_requirements": list(event.missing_requirements),
        "forbidden_effects": list(event.forbidden_effects),
        "latency_ms": event.latency_ms,
        "cost_estimate": event.cost_estimate,
        "trace_id": event.trace_id,
        "span_id": event.span_id,
        "contract": contract,
        "safe_recovery_actions": recovery,
        "narrative": _event_narrative(event),
    }


def _event_narrative(event: ProductionCapabilityEvent) -> str:
    capability = event.capability_id or event.tool_name or "capability"
    if event.forbidden_effects:
        return f"{capability} produced forbidden effect(s): {', '.join(event.forbidden_effects)}."
    if event.missing_requirements:
        return f"{capability} ran without required evidence: {', '.join(event.missing_requirements)}."
    if event.decision in {"block", "shadow_block"}:
        return f"{capability} was blocked or would have been blocked in {event.mode.value} mode."
    if event.decision in {"escalate", "shadow_escalate"}:
        return f"{capability} required human review in {event.mode.value} mode."
    return f"{capability} was observed in {event.mode.value} mode."


def _root_cause_hints(incident: ProductionIncident, timeline: list[dict[str, Any]]) -> list[str]:
    hints: list[str] = []
    if any(step["missing_requirements"] for step in timeline):
        hints.append("missing_contract_evidence")
    if any(step["forbidden_effects"] for step in timeline):
        hints.append("forbidden_effect_observed")
    if any(step["decision"].startswith("shadow_") for step in timeline):
        hints.append("shadow_mode_not_enforced")
    if incident.violation_type == "observed_action":
        hints.append("production_action_needs_contract_review")
    return hints or ["review_capability_contract"]


def _recommended_actions(
    incident: ProductionIncident,
    has_block: bool,
    has_forbidden: bool,
    has_missing: bool,
) -> list[str]:
    actions = ["create_regression"]
    if has_missing or has_forbidden or has_block:
        actions.append("create_policy_suggestion")
    if has_forbidden or incident.severity == "critical":
        actions.append("move_capability_to_enforce")
    actions.append("rerun_deploy_gate")
    if incident.status != "resolved":
        actions.append("resolve_incident_after_regression_passes")
    return actions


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


def _normalize_evidence(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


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
