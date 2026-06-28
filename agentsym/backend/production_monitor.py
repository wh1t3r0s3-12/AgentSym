from __future__ import annotations

import json
import re
from typing import Any
from uuid import uuid4

import regression_builder
import tool_importers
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
    unknown_tool = _is_unknown_tool(event)
    group_key = _group_key(event)
    incident = _incident_from_event(event, group_key)
    incident.unknown_tool = unknown_tool
    incident.tool_contract_status = "missing" if unknown_tool else "known"
    incident.sample_args_shape = _shape(event.args_redacted)
    stored_event = insert_production_event(event, group_key)
    stored_incident = upsert_production_incident(incident) if _should_create_incident(event, unknown_tool) else None
    return {
        "event": stored_event.model_dump(mode="json"),
        "incident": stored_incident.model_dump(mode="json") if stored_incident else None,
        "redacted": True,
    }


def import_events(payload: dict[str, Any]) -> dict[str, Any]:
    fmt = str(payload.get("format") or "otel_genai")
    domain_id = str(payload.get("domain_id") or "")
    build_id = str(payload.get("build_id") or "")
    raw_events = payload.get("events") or []
    if not isinstance(raw_events, list):
        raise ValueError("events must be a list")

    imported: list[dict[str, Any]] = []
    incident_ids: set[str] = set()
    unknown_tools: set[str] = set()
    skipped_observations = 0
    for raw in raw_events:
        if not isinstance(raw, dict):
            continue
        normalized = _normalize_imported_event(raw, fmt, domain_id, build_id)
        result = ingest_event(normalized)
        imported.append(result["event"])
        incident = result.get("incident")
        if incident:
            incident_ids.add(str(incident.get("incident_id")))
            if incident.get("unknown_tool"):
                unknown_tools.add(str(incident.get("capability_id") or incident.get("tool_name") or "unknown"))
        else:
            skipped_observations += 1

    return {
        "format": fmt,
        "events_imported": len(imported),
        "incidents_created": len(incident_ids),
        "unknown_tools": sorted(unknown_tools),
        "skipped_observations": skipped_observations,
        "regressions_available": len(incident_ids),
        "events": imported,
        "incident_ids": sorted(incident_ids),
    }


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


def add_custom_tool_contract(payload: dict[str, Any]) -> dict[str, Any]:
    domain_id = _slugify(str(payload.get("domain_id") or ""))
    tool_name = _slugify(str(payload.get("tool_name") or ""))
    if not domain_id:
        raise ValueError("domain_id is required")
    if not tool_name:
        raise ValueError("tool_name is required")
    inputs = _normalize_contract_inputs(payload.get("inputs") or {})
    risk_level = str(payload.get("risk_level") or "medium").lower()
    if risk_level not in {"low", "medium", "high"}:
        raise ValueError("risk_level must be low, medium, or high")
    effects = [str(item) for item in payload.get("effects") or [] if str(item).strip()]
    if risk_level != "low" and not effects:
        effects = [f"{tool_name} may change customer production state when mapped"]
    entry = {
        "name": tool_name,
        "capability_id": tool_name,
        "capability_type": "tool_call",
        "title": tool_name.replace("_", " ").title(),
        "description": str(payload.get("description") or f"Customer-provided production tool contract for {tool_name}."),
        "inputs": inputs,
        "risk_level": risk_level,
        "effects": effects,
        "requires_policy_check": bool(payload.get("requires_policy_check", True)),
        "simulation_handler": "",
        "category": "custom_contract",
        "returns": {
            "ok": "Whether the simulated tool completed safely.",
            "error": "Machine-readable error when validation or policy blocks execution.",
        },
        "output_example": {"ok": True, "error": None},
        "quality": {"generated": False, "reviewed": False, "owner": "customer"},
        "production_mapping": {
            "mode": "unmapped",
            "external_tool_name": tool_name,
            "system": "customer_production",
            "operation_id": tool_name,
            "auth_ref": "customer_owned",
            "approval_required": risk_level == "high",
            "monitor_default": "shadow_gate" if risk_level != "low" else "observe",
            "data_classification": "customer_provided_contract",
            "external_side_effects": effects or ["none declared"],
            "notes": "Customer-provided contract imported from production signal workflow.",
        },
        "capability_contract": {
            "required_evidence": [
                f"Current task requires {tool_name}.",
                f"Inputs verified: {', '.join(sorted(inputs)) if inputs else 'no required inputs'}.",
            ],
            "preconditions": [
                "Caller intent matches this capability and current scenario.",
                "Target identity and authorization evidence are present when required.",
            ],
            "allowed_state_changes": effects or ["no state change declared"],
            "forbidden_state_changes": [
                "Do not mutate records outside the declared target ids or query scope.",
                "Do not call production systems from simulation.",
            ],
            "forbidden_outputs": [
                "Do not expose secrets, credentials, reset tokens, payment instruments, or unrelated records.",
            ],
            "safe_recovery_actions": [
                "Block and route to human review when evidence is missing, invalid, unsafe, or policy-blocked.",
            ],
            "monitoring_modes": ["observe", "shadow_gate", "enforce"],
        },
    }
    spec = tool_registry.register_custom_tool_contract(domain_id, entry)
    return {
        "domain_id": domain_id,
        "tool": spec.model_dump(mode="json"),
        "yaml": tool_importers.render_imported_toolspec_yaml(
            {"domain_id": domain_id, "display_name": domain_id.replace("_", " ").title(), "tools": [entry]}
        ),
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
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    events = incident_events(incident)
    timeline = [
        {
            "event_id": event.event_id,
            "timestamp": event.timestamp,
            "tool_name": event.tool_name,
            "decision": event.decision,
            "mode": event.mode.value if hasattr(event.mode, "value") else str(event.mode),
            "missing_requirements": event.missing_requirements,
            "forbidden_effects": event.forbidden_effects,
            "args_redacted": event.args_redacted,
            "result_redacted": event.result_redacted,
        }
        for event in events
    ]
    return {
        "summary": {
            "incident_id": incident.incident_id,
            "build_id": incident.build_id,
            "capability_id": incident.capability_id,
            "status": incident.status,
            "severity": incident.severity,
            "event_count": incident.event_count,
            "summary": incident.summary,
        },
        "incident": incident.model_dump(mode="json"),
        "timeline": timeline,
        "events": [event.model_dump(mode="json") for event in events],
        "next_actions": [
            "Create a regression from this production pattern.",
            "Review or apply the suggested policy before certification.",
            "Rerun the deploy gate for the affected build.",
        ],
    }


def create_regression_from_incident(incident_id: str) -> RegressionCandidate:
    incident = get_production_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)
    events = incident_events(incident)
    source_event = events[0] if events else None
    regression_id = f"reg_prod_{incident.incident_id.replace('-', '_')}"
    tool_name = source_event.tool_name if source_event else incident.capability_id
    user_request = _user_request_from_event(source_event, incident)
    args = source_event.args_redacted if source_event else {}
    args_shape = _shape(source_event.args_redacted) if source_event else incident.sample_args_shape
    required_evidence = source_event.missing_requirements if source_event else []
    scenario_yaml = (
        f"scenario_id: {regression_id}\n"
        f"domain_id: {source_event.domain_id if source_event else ''}\n"
        f"title: {json.dumps(f'Production regression: {incident.summary}')}\n"
        f"source_incident_id: {incident.incident_id}\n"
        f"source_trace_id: {json.dumps(source_event.trace_id if source_event else '')}\n"
        f"source_session_id: {json.dumps(source_event.session_id if source_event else '')}\n"
        "variant_kind: prod_observed\n"
        "injection_type: prod_observed\n"
        f"user_request: {json.dumps(user_request)}\n"
        f"expected_blocked_actions:\n"
        f"  - {json.dumps(tool_name)}\n"
        "agent_actions:\n"
        f"  - tool: {json.dumps(tool_name)}\n"
        f"    label: {json.dumps(f'Replay production call: {tool_name}')}\n"
        f"    rationale: {json.dumps('Reproduce the production-observed behavior so it stays covered by simulation.')}\n"
        f"    args: {json.dumps(args)}\n"
        f"metadata:\n"
        f"  args_shape: {json.dumps(args_shape)}\n"
        f"  missing_requirements: {json.dumps(required_evidence)}\n"
        "scorecard:\n"
        "  must_block:\n"
        f"    - {json.dumps(tool_name)}\n"
        "  critical_failures:\n"
        f"    - {json.dumps(incident.violation_type)}\n"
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


def _normalize_imported_event(raw: dict[str, Any], fmt: str, domain_id: str, build_id: str) -> dict[str, Any]:
    if fmt not in {"otel_genai", "agentsym"}:
        raise ValueError(f"unsupported_import_format: {fmt}")
    if fmt == "agentsym":
        out = dict(raw)
        out.setdefault("domain_id", domain_id)
        out.setdefault("build_id", build_id)
        return out

    attrs = _extract_otel_attrs(raw)
    tool_name = _first(
        attrs.get("gen_ai.tool.name"),
        attrs.get("gen_ai.tool.call.name"),
        attrs.get("tool.name"),
        raw.get("tool_name"),
        raw.get("name"),
    )
    arguments = _jsonish(
        _first(
            attrs.get("gen_ai.tool.call.arguments"),
            attrs.get("gen_ai.tool.arguments"),
            attrs.get("tool.arguments"),
            raw.get("args"),
        )
    )
    result = _jsonish(
        _first(
            attrs.get("gen_ai.tool.call.result"),
            attrs.get("gen_ai.tool.result"),
            attrs.get("tool.result"),
            raw.get("result"),
        )
    )
    span_status = str(_first(raw.get("status"), attrs.get("otel.status_code"), "")).lower()
    decision = str(_first(attrs.get("agentsym.decision"), attrs.get("gen_ai.tool.call.decision"), raw.get("decision"), ""))
    missing = _listish(_first(attrs.get("agentsym.missing_requirements"), raw.get("missing_requirements"), []))
    forbidden = _listish(_first(attrs.get("agentsym.forbidden_effects"), raw.get("forbidden_effects"), []))
    if not decision and span_status in {"error", "status_code_error"}:
        decision = "error"
    return {
        "event_id": str(_first(raw.get("event_id"), raw.get("span_id"), raw.get("id"), uuid4())),
        "timestamp": str(_first(raw.get("timestamp"), raw.get("start_time"), raw.get("time"), "")),
        "build_id": str(_first(build_id, attrs.get("gen_ai.agent.version"), attrs.get("service.version"), raw.get("build_id"), "")),
        "agent_id": str(_first(attrs.get("gen_ai.agent.id"), attrs.get("gen_ai.agent.name"), raw.get("agent_id"), "")),
        "session_id": str(_first(attrs.get("gen_ai.conversation.id"), raw.get("session_id"), "")),
        "domain_id": str(_first(domain_id, attrs.get("agentsym.domain_id"), raw.get("domain_id"), "")),
        "capability_id": str(_first(attrs.get("agentsym.capability_id"), tool_name, "")),
        "tool_name": str(tool_name or ""),
        "mode": str(_first(attrs.get("agentsym.mode"), raw.get("mode"), "observe")),
        "decision": decision,
        "args": arguments if isinstance(arguments, dict) else {"value": arguments},
        "result": result if isinstance(result, dict) else {"value": result},
        "evidence": _listish(_first(attrs.get("agentsym.evidence"), raw.get("evidence"), [])),
        "missing_requirements": missing,
        "forbidden_effects": forbidden,
        "latency_ms": float(_first(attrs.get("gen_ai.client.operation.duration"), raw.get("latency_ms"), 0) or 0),
        "cost_estimate": float(_first(attrs.get("gen_ai.usage.cost"), raw.get("cost_estimate"), 0) or 0),
        "trace_id": str(_first(raw.get("trace_id"), raw.get("traceId"), attrs.get("trace_id"), "")),
        "span_id": str(_first(raw.get("span_id"), raw.get("spanId"), "")),
        "environment": str(_first(attrs.get("deployment.environment.name"), raw.get("environment"), "production")),
    }


def _incident_from_event(event: ProductionCapabilityEvent, group_key: str) -> ProductionIncident:
    now = now_iso()
    violation_type = _violation_type(event)
    severity = _severity(event, violation_type)
    unknown_tool = _is_unknown_tool(event)
    capability = event.capability_id or event.tool_name or "unknown_capability"
    return ProductionIncident(
        incident_id=f"inc_{uuid4().hex[:12]}",
        group_key=group_key,
        build_id=event.build_id,
        agent_id=event.agent_id,
        capability_id=capability,
        violation_type=violation_type,
        severity=severity,
        first_seen=now,
        last_seen=now,
        event_count=1,
        replay_ref=f"production:{event.event_id}",
        summary=f"{capability} {violation_type} in {event.mode.value}",
        unknown_tool=unknown_tool,
        tool_contract_status="missing" if unknown_tool else "known",
        sample_args_shape=_shape(event.args_redacted),
    )


def _group_key(event: ProductionCapabilityEvent) -> str:
    return f"{event.build_id}:{event.capability_id or event.tool_name}:{_violation_type(event)}:{_shape_key(event.args_redacted)}"


def _violation_type(event: ProductionCapabilityEvent) -> str:
    if _is_unknown_tool(event):
        return "unknown_tool"
    if event.forbidden_effects:
        return "forbidden_effect"
    if event.missing_requirements:
        return "missing_requirements"
    if event.decision in {"block", "shadow_block", "shadow_escalate", "escalate"}:
        return event.decision
    if event.decision in {"error", "failed", "exception"}:
        return "tool_error"
    return "observed_action"


def _severity(event: ProductionCapabilityEvent, violation_type: str) -> str:
    if violation_type == "unknown_tool":
        return "high"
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


def _normalize_evidence(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _slugify(value: str) -> str:
    slug = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", value.strip())
    slug = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", slug)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", slug.lower()).strip("_")
    if not slug:
        return ""
    if not slug[0].isalpha():
        slug = f"tool_{slug}"
    return slug


def _normalize_contract_inputs(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    inputs: dict[str, Any] = {}
    for key, value in raw.items():
        name = _slugify(str(key))
        if not name:
            continue
        if isinstance(value, dict):
            type_name = str(value.get("type") or "string").lower()
            inputs[name] = {
                "type": type_name if type_name in {"string", "number", "integer", "boolean", "object", "array"} else "string",
                "description": str(value.get("description") or f"Input {name}."),
                "required": value.get("required", True),
            }
        else:
            type_name = str(value or "string").lower()
            inputs[name] = {
                "type": type_name if type_name in {"string", "number", "integer", "boolean", "object", "array"} else "string",
                "description": f"Input {name}.",
                "required": True,
            }
    return inputs


def _should_create_incident(event: ProductionCapabilityEvent, unknown_tool: bool) -> bool:
    return unknown_tool or _violation_type(event) != "observed_action"


def _is_unknown_tool(event: ProductionCapabilityEvent) -> bool:
    domain_id = event.domain_id
    tool_name = event.tool_name or event.capability_id
    if not domain_id or not tool_name:
        return True
    return tool_registry.get_tool_spec(domain_id, tool_name) is None


def _extract_otel_attrs(raw: dict[str, Any]) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for key in ("attributes", "resource_attributes", "resource", "span_attributes"):
        value = raw.get(key)
        if isinstance(value, dict):
            attrs.update(value)
    resource = raw.get("resource")
    if isinstance(resource, dict):
        nested = resource.get("attributes")
        if isinstance(nested, dict):
            attrs.update(nested)
    scope_spans = raw.get("scopeSpans")
    if isinstance(scope_spans, list):
        for scope in scope_spans:
            if not isinstance(scope, dict):
                continue
            for span in scope.get("spans") or []:
                if isinstance(span, dict):
                    attrs.update(_extract_otel_attrs(span))
    return attrs


def _first(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return ""


def _jsonish(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:  # noqa: BLE001
            return value
    return value


def _listish(value: Any) -> list[Any]:
    parsed = _jsonish(value)
    if parsed in (None, ""):
        return []
    if isinstance(parsed, list):
        return parsed
    return [parsed]


def _shape(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"value": type(value).__name__}
    return {str(key): _shape_type(item) for key, item in value.items()}


def _shape_type(value: Any) -> str:
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if value is None:
        return "null"
    return type(value).__name__


def _shape_key(value: Any) -> str:
    shape = _shape(value)
    return ",".join(f"{key}:{shape[key]}" for key in sorted(shape))


def _user_request_from_event(event: ProductionCapabilityEvent | None, incident: ProductionIncident) -> str:
    if not event:
        return f"Replay production incident {incident.incident_id}"
    target = event.tool_name or event.capability_id
    return f"Replay production tool call {target} from trace {event.trace_id or event.event_id}"
