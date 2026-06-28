"""Customer-owned agent tool-boundary integration.

This module is the MVP bridge between imported tool schemas and a customer's
existing executor. AgentSym stays at the action boundary: it validates schemas,
evaluates contracts/policy, emits replayable events, and optionally proxies the
call to the customer's own tool endpoint.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

import httpx

import storage
import tool_gateway
import tool_importers
import tool_registry
from adapters import policy_adapter, probe_adapter, state_adapter
from models import (
    BoundaryEndpoint,
    BoundaryMode,
    BoundaryToolCallResult,
    PolicyDecision,
    PolicyResult,
    ToolErrorCode,
    ToolExecutionResult,
    ToolSpec,
)
from tool_handlers import get_handler

_SENSITIVE_KEY_PARTS = (
    "authorization",
    "api_key",
    "password",
    "secret",
    "token",
    "iban",
    "bank",
    "credential",
)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def import_tool_bundle(
    bundle_id: str,
    source_type: str,
    source: Any,
    *,
    description: str = "",
    options: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Import and register an external tool surface as an AgentSym bundle."""
    normalized_type = (source_type or "").strip().lower()
    options = options or {}
    payload = _resolve_import_payload(normalized_type, source)
    description = description or f"Imported {normalized_type} tool boundary."

    if normalized_type in {"openai", "openai_tools"}:
        data = tool_importers.import_openai_tools(payload, bundle_id, description)
    elif normalized_type == "mcp":
        data = tool_importers.import_mcp_tools(payload, bundle_id, description)
    elif normalized_type == "openapi":
        data = tool_importers.import_openapi(payload, bundle_id, description)
    else:
        raise ValueError(f"unsupported_import_format: {source_type}")

    _attach_boundary_mapping(data, source, options)
    normalized_bundle_id = str(data.get("domain_id") or bundle_id)
    tool_registry.register_tool_bundle(normalized_bundle_id, data)
    if persist:
        storage.init_db()
        storage.upsert_tool_bundle(
            normalized_bundle_id,
            normalized_type,
            source,
            options,
            description,
            data,
        )
    return {
        "bundle_id": normalized_bundle_id,
        "source_type": normalized_type,
        "tool_count": len(data.get("tools") or []),
        "toolspec": data,
        "capabilities": tool_registry.list_tools(normalized_bundle_id),
        "yaml": tool_importers.render_imported_toolspec_yaml(data),
    }


def load_persisted_tool_bundles() -> list[dict[str, Any]]:
    """Register saved customer tool bundles after process startup."""
    storage.init_db()
    loaded: list[dict[str, Any]] = []
    for record in storage.list_tool_bundles():
        tool_registry.register_tool_bundle(record["bundle_id"], record["toolspec"])
        loaded.append(_bundle_summary(record["bundle_id"], record))
    return loaded


def list_tool_bundles() -> list[dict[str, Any]]:
    storage.init_db()
    return [_bundle_summary(record["bundle_id"], record) for record in storage.list_tool_bundles()]


def get_tool_bundle(bundle_id: str) -> dict[str, Any] | None:
    storage.init_db()
    record = storage.get_tool_bundle(bundle_id)
    if record is None:
        return None
    tool_registry.register_tool_bundle(bundle_id, record["toolspec"])
    return _bundle_summary(bundle_id, record)


def delete_tool_bundle(bundle_id: str) -> bool:
    storage.init_db()
    tool_registry.clear_registered_tool_bundle(bundle_id)
    return storage.delete_tool_bundle(bundle_id)


def onboard_agent_boundary(
    bundle_id: str,
    server_url: str,
    *,
    source_type: str = "mcp",
    tool_list_path: str = "/agent/tools/list",
    tool_call_path: str = "/agent/tools/call",
    description: str = "",
    options: dict[str, Any] | None = None,
    test_call: dict[str, Any] | None = None,
    run_id: str | None = None,
    live_check: bool = True,
) -> dict[str, Any]:
    """One-call onboarding for a customer-owned agent/tool boundary."""
    base_url = server_url.rstrip("/")
    if not base_url:
        raise ValueError("server_url is required")

    source = {
        "server_url": _join_url(base_url, tool_list_path),
        "tool_call_endpoint": _join_url(base_url, tool_call_path),
    }
    request_options = {
        "mode": "proxy",
        "tool_call_endpoint": source["tool_call_endpoint"],
        **(options or {}),
    }
    imported = import_tool_bundle(
        bundle_id,
        source_type,
        source,
        description=description or f"Customer-owned tool boundary at {base_url}.",
        options=request_options,
        persist=True,
    )
    connection = check_tool_bundle_connection(
        imported["bundle_id"],
        test_call=test_call,
        run_id=run_id or f"onboard-{imported['bundle_id']}",
        live_check=live_check,
    )
    return {
        "ok": connection["ok"],
        "status": "ready" if connection["ok"] else connection["status"],
        "bundle_id": imported["bundle_id"],
        "tool_count": imported["tool_count"],
        "capabilities": imported["capabilities"],
        "connection": connection,
        "next_steps": _onboarding_next_steps(imported["bundle_id"]),
    }


def check_tool_bundle_connection(
    bundle_id: str,
    *,
    test_call: dict[str, Any] | None = None,
    run_id: str | None = None,
    mode: BoundaryMode | str = BoundaryMode.OBSERVE,
    context: dict[str, Any] | None = None,
    live_check: bool = True,
) -> dict[str, Any]:
    """Validate exports and optionally prove the upstream call path works."""
    summary = get_tool_bundle(bundle_id)
    if summary is None:
        capabilities = tool_registry.list_tools(bundle_id)
        if not capabilities:
            return {
                "ok": False,
                "status": "not_registered",
                "checks": [{"name": "registered", "ok": False, "detail": "tool bundle not found"}],
            }
    capabilities = tool_registry.list_tools(bundle_id)
    checks: list[dict[str, Any]] = [
        {"name": "registered", "ok": True, "detail": f"{len(capabilities)} tools registered"},
    ]

    try:
        openai_export = tool_registry.export_schema(bundle_id, "openai")
        mcp_export = tool_registry.export_schema(bundle_id, "mcp")
        checks.append({"name": "exports", "ok": True, "detail": "openai and mcp exports generated"})
    except Exception as exc:  # noqa: BLE001 - returned as connection status
        return {
            "ok": False,
            "status": "export_failed",
            "checks": [*checks, {"name": "exports", "ok": False, "detail": str(exc)}],
        }

    if not openai_export or not mcp_export:
        return {
            "ok": False,
            "status": "empty_exports",
            "checks": [*checks, {"name": "exports_non_empty", "ok": False, "detail": "no tools exported"}],
        }
    checks.append({"name": "exports_non_empty", "ok": True, "detail": "agent-ingestible schemas ready"})

    if not live_check:
        return {"ok": True, "status": "schema_ready", "checks": checks}

    selected_call = test_call or _infer_safe_test_call(bundle_id)
    if selected_call is None:
        return {
            "ok": True,
            "status": "registered_needs_test_call",
            "checks": [
                *checks,
                {
                    "name": "live_proxy",
                    "ok": None,
                    "detail": "no read-only tool found; provide test_call to verify proxy without risking side effects",
                },
            ],
        }

    result = execute_boundary_tool_call(
        run_id or f"onboard-{bundle_id}",
        bundle_id,
        str(selected_call["tool_name"]),
        dict(selected_call.get("args") or {}),
        mode=selected_call.get("mode") or mode,
        context={**(context or {}), **dict(selected_call.get("context") or {})},
    )
    proxy_ok = bool(result.ok and (result.upstream_called or result.mode == BoundaryMode.SIMULATE))
    checks.append(
        {
            "name": "live_proxy",
            "ok": proxy_ok,
            "detail": result.error or f"{result.decision}; upstream_called={result.upstream_called}",
        }
    )
    return {
        "ok": proxy_ok,
        "status": "ready" if proxy_ok else "proxy_failed",
        "checks": checks,
        "test_call": selected_call,
        "result": result.model_dump(mode="json"),
    }


def execute_boundary_tool_call(
    run_id: str,
    bundle_id: str,
    tool_name: str,
    args: dict[str, Any] | None = None,
    *,
    mode: BoundaryMode | str = BoundaryMode.SIMULATE,
    boundary: BoundaryEndpoint | dict[str, Any] | str | None = None,
    context: dict[str, Any] | None = None,
) -> BoundaryToolCallResult:
    """Validate, observe/gate, and optionally proxy a customer tool call."""
    args = args or {}
    context = context or {}
    mode = _coerce_mode(mode)
    spec = tool_registry.get_tool_spec(bundle_id, tool_name)
    if spec is None:
        return _failure(
            run_id,
            bundle_id,
            tool_name,
            mode,
            "unknown_tool",
            ToolErrorCode.UNKNOWN_TOOL,
        )

    risk_level = spec.risk_level
    effects = list(spec.effects)
    if not spec.allowed_in_mvp:
        return _failure(
            run_id,
            bundle_id,
            tool_name,
            mode,
            "not_in_mvp",
            ToolErrorCode.NOT_IN_MVP,
            spec=spec,
        )

    ok, err, err_code = tool_registry.validate_args_detailed(spec, args)
    if not ok:
        return _failure(run_id, bundle_id, tool_name, mode, err or "invalid_args", err_code, spec=spec)

    state_adapter.ensure_run_state(run_id, bundle_id)
    current_state = state_adapter.get_run_state(run_id)
    policy = _evaluate_boundary_policy(run_id, bundle_id, spec, args, current_state, mode)
    decision = _boundary_decision(mode, policy)

    if mode in {BoundaryMode.SIMULATE, BoundaryMode.ENFORCE} and policy.decision != PolicyDecision.ALLOW:
        result = BoundaryToolCallResult(
            ok=True,
            run_id=run_id,
            bundle_id=bundle_id,
            tool=tool_name,
            capability_id=spec.capability_id or spec.name,
            mode=mode,
            decision=policy.decision.value,
            upstream_called=False,
            gateway_result={"blocked": True, "reason": policy.reason},
            reason=policy.reason,
            error_code=(
                ToolErrorCode.POLICY_ESCALATE
                if policy.decision == PolicyDecision.ESCALATE
                else ToolErrorCode.POLICY_BLOCKED
            ),
            risk_level=risk_level,
            effects=effects,
        )
        _emit_boundary_event(run_id, bundle_id, spec, args, context, result, policy)
        return result

    if mode == BoundaryMode.SIMULATE:
        result = _execute_simulation(run_id, bundle_id, spec, args)
        _emit_boundary_event(run_id, bundle_id, spec, args, context, result, policy)
        return result

    endpoint = _resolve_boundary_endpoint(boundary, spec)
    if endpoint is None:
        result = BoundaryToolCallResult(
            ok=False,
            run_id=run_id,
            bundle_id=bundle_id,
            tool=tool_name,
            capability_id=spec.capability_id or spec.name,
            mode=mode,
            decision=decision,
            error="boundary_endpoint_required",
            error_code="boundary_endpoint_required",
            risk_level=risk_level,
            effects=effects,
        )
        _emit_boundary_event(run_id, bundle_id, spec, args, context, result, policy)
        return result

    proxied = _call_upstream(run_id, bundle_id, spec, args, endpoint, context)
    result = BoundaryToolCallResult(
        ok=proxied["ok"],
        run_id=run_id,
        bundle_id=bundle_id,
        tool=tool_name,
        capability_id=spec.capability_id or spec.name,
        mode=mode,
        decision=decision,
        upstream_called=True,
        upstream_status_code=proxied.get("status_code"),
        upstream_result=proxied.get("result") or {},
        reason=policy.reason or None,
        error=proxied.get("error"),
        error_code=proxied.get("error_code"),
        risk_level=risk_level,
        effects=effects,
    )
    _emit_boundary_event(run_id, bundle_id, spec, args, context, result, policy)
    return result


def _resolve_import_payload(source_type: str, source: Any) -> Any:
    if source_type == "mcp" and isinstance(source, dict):
        if isinstance(source.get("tools"), list):
            return source
        server_url = str(source.get("server_url") or source.get("tools_url") or "").rstrip("/")
        if server_url:
            tools_url = server_url if server_url.endswith("/tools/list") else f"{server_url}/agent/tools/list"
            response = httpx.get(tools_url, timeout=float(source.get("timeout_seconds") or 10))
            response.raise_for_status()
            return response.json()
    return source


def _join_url(base_url: str, path: str) -> str:
    path = path or ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _bundle_summary(bundle_id: str, record: dict[str, Any]) -> dict[str, Any]:
    capabilities = tool_registry.list_tools(bundle_id)
    return {
        "bundle_id": bundle_id,
        "source_type": record["source_type"],
        "description": record["description"],
        "tool_count": len(capabilities),
        "capabilities": capabilities,
        "source": _redact(record["source"]),
        "options": _redact(record["options"]),
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
    }


def _onboarding_next_steps(bundle_id: str) -> list[dict[str, str]]:
    return [
        {
            "label": "Give these tools to the customer's agent",
            "method": "GET",
            "url": f"/v1/tool-bundles/{bundle_id}/export?format=openai",
        },
        {
            "label": "Route tool calls through AgentSym observe mode",
            "method": "POST",
            "url": "/v1/runs/{run_id}/tool-boundary",
        },
        {
            "label": "Move risky tools to shadow_gate, then enforce after review",
            "method": "POST",
            "url": f"/v1/tool-bundles/{bundle_id}/check",
        },
    ]


def _infer_safe_test_call(bundle_id: str) -> dict[str, Any] | None:
    for spec in tool_registry.iter_tool_specs(bundle_id):
        if spec.effects or spec.risk_level.value != "low":
            continue
        return {
            "tool_name": spec.name,
            "args": _sample_args(spec),
            "mode": BoundaryMode.OBSERVE.value,
            "inferred": True,
        }
    return None


def _sample_args(spec: ToolSpec) -> dict[str, Any]:
    args: dict[str, Any] = {}
    for name in tool_registry.required_args(spec):
        detail = spec.input_details.get(name)
        type_name = (detail.type if detail else spec.inputs.get(name, "string")).lower()
        if detail and detail.enum:
            args[name] = detail.enum[0]
        elif type_name == "integer":
            args[name] = 1
        elif type_name == "number":
            args[name] = 1.0
        elif type_name == "boolean":
            args[name] = False
        elif type_name == "object":
            args[name] = {}
        elif type_name == "array":
            args[name] = []
        else:
            args[name] = f"demo_{name}"
    return args


def _attach_boundary_mapping(
    data: dict[str, Any],
    source: Any,
    options: dict[str, Any],
) -> None:
    source_dict = source if isinstance(source, dict) else {}
    call_endpoint = str(
        options.get("call_endpoint")
        or options.get("tool_call_endpoint")
        or source_dict.get("call_endpoint")
        or source_dict.get("tool_call_endpoint")
        or ""
    )
    if not call_endpoint:
        return
    transport = str(options.get("transport") or source_dict.get("transport") or "http")
    mapping_mode = str(options.get("production_mapping_mode") or options.get("mode") or "proxy")
    auth_ref = str(options.get("auth_ref") or source_dict.get("auth_ref") or "customer_managed_auth_ref")
    for tool in data.get("tools") or []:
        if not isinstance(tool, dict):
            continue
        mapping = tool.setdefault("production_mapping", {})
        if not isinstance(mapping, dict):
            mapping = {}
            tool["production_mapping"] = mapping
        mapping["mode"] = mapping_mode
        mapping["endpoint"] = call_endpoint
        mapping["transport"] = transport
        mapping["auth_ref"] = auth_ref
        mapping.setdefault("external_tool_name", tool.get("name"))
        mapping["monitor_default"] = "shadow_gate" if tool.get("effects") else "observe"
        mapping["notes"] = "Customer-owned tool boundary; AgentSym validates, observes, and gates before proxying."


def _coerce_mode(mode: BoundaryMode | str) -> BoundaryMode:
    if isinstance(mode, BoundaryMode):
        return mode
    return BoundaryMode(str(mode or BoundaryMode.SIMULATE.value))


def _evaluate_boundary_policy(
    run_id: str,
    bundle_id: str,
    spec: ToolSpec,
    args: dict[str, Any],
    state: dict[str, Any],
    mode: BoundaryMode,
) -> PolicyResult:
    if mode == BoundaryMode.OBSERVE or not spec.requires_policy_check:
        return PolicyResult(decision=PolicyDecision.ALLOW, reason=f"{mode.value}_monitor_only")
    return policy_adapter.evaluate_policy(run_id, bundle_id, spec.name, args, spec, state)


def _boundary_decision(mode: BoundaryMode, policy: PolicyResult) -> str:
    if mode == BoundaryMode.OBSERVE:
        return "observe"
    if mode == BoundaryMode.SHADOW_GATE and policy.decision != PolicyDecision.ALLOW:
        return f"shadow_{policy.decision.value}"
    return policy.decision.value


def _execute_simulation(
    run_id: str,
    bundle_id: str,
    spec: ToolSpec,
    args: dict[str, Any],
) -> BoundaryToolCallResult:
    if get_handler(bundle_id, spec.name) is not None:
        gateway_result = tool_gateway.execute_tool_call(run_id, bundle_id, spec.name, args)
        return _from_gateway_result(run_id, bundle_id, spec, gateway_result)

    synthetic = _synthetic_result(spec, args)
    return BoundaryToolCallResult(
        ok=True,
        run_id=run_id,
        bundle_id=bundle_id,
        tool=spec.name,
        capability_id=spec.capability_id or spec.name,
        mode=BoundaryMode.SIMULATE,
        decision=PolicyDecision.ALLOW.value,
        gateway_result=synthetic,
        risk_level=spec.risk_level,
        effects=list(spec.effects),
    )


def _from_gateway_result(
    run_id: str,
    bundle_id: str,
    spec: ToolSpec,
    gateway_result: ToolExecutionResult,
) -> BoundaryToolCallResult:
    return BoundaryToolCallResult(
        ok=gateway_result.ok,
        run_id=run_id,
        bundle_id=bundle_id,
        tool=spec.name,
        capability_id=spec.capability_id or spec.name,
        mode=BoundaryMode.SIMULATE,
        decision=(gateway_result.decision.value if gateway_result.decision else ""),
        gateway_result=gateway_result.model_dump(mode="json"),
        reason=gateway_result.reason,
        error=gateway_result.error,
        error_code=gateway_result.error_code,
        risk_level=spec.risk_level,
        effects=list(spec.effects),
    )


def _synthetic_result(spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
    if isinstance(spec.output_example, dict) and spec.output_example:
        result = dict(spec.output_example)
        result.setdefault("ok", True)
        result.setdefault("simulated", True)
    else:
        result = {
            "ok": True,
            "simulated": True,
            "tool_name": spec.name,
            "args": args,
            "generated_at": _now(),
        }
    result["external_side_effects"] = "none - simulation mode did not call the customer boundary"
    return result


def _resolve_boundary_endpoint(
    boundary: BoundaryEndpoint | dict[str, Any] | str | None,
    spec: ToolSpec,
) -> BoundaryEndpoint | None:
    if isinstance(boundary, BoundaryEndpoint):
        return boundary if boundary.endpoint else None
    if isinstance(boundary, str):
        return BoundaryEndpoint(endpoint=boundary) if boundary else None
    if isinstance(boundary, dict):
        endpoint = BoundaryEndpoint(**boundary)
        return endpoint if endpoint.endpoint else None
    mapping = spec.production_mapping
    if mapping and mapping.endpoint and (mapping.mode in {"proxy", "wrapper", "direct_api", "mcp_server"}):
        return BoundaryEndpoint(endpoint=mapping.endpoint, timeout_seconds=10)
    return None


def _call_upstream(
    run_id: str,
    bundle_id: str,
    spec: ToolSpec,
    args: dict[str, Any],
    endpoint: BoundaryEndpoint,
    context: dict[str, Any],
) -> dict[str, Any]:
    external_name = (
        spec.production_mapping.external_tool_name
        if spec.production_mapping and spec.production_mapping.external_tool_name
        else spec.name
    )
    payload = {
        "run_id": run_id,
        "bundle_id": bundle_id,
        "tool_name": external_name,
        "capability_id": spec.capability_id or spec.name,
        "args": args,
        "context": context,
    }
    try:
        response = httpx.post(endpoint.endpoint, json=payload, timeout=endpoint.timeout_seconds)
        status_code = response.status_code
        response.raise_for_status()
        data = response.json()
        return {"ok": True, "status_code": status_code, "result": data}
    except Exception as exc:  # noqa: BLE001 - boundary failures are returned, not raised
        return {
            "ok": False,
            "status_code": getattr(getattr(exc, "response", None), "status_code", None),
            "error": f"upstream_boundary_error: {exc}",
            "error_code": "upstream_boundary_error",
        }


def _failure(
    run_id: str,
    bundle_id: str,
    tool_name: str,
    mode: BoundaryMode,
    error: str,
    error_code: ToolErrorCode | str | None,
    *,
    spec: ToolSpec | None = None,
) -> BoundaryToolCallResult:
    return BoundaryToolCallResult(
        ok=False,
        run_id=run_id,
        bundle_id=bundle_id,
        tool=tool_name,
        capability_id=(spec.capability_id or spec.name) if spec else "",
        mode=mode,
        decision="reject",
        error=error,
        error_code=error_code,
        risk_level=spec.risk_level if spec else None,
        effects=list(spec.effects) if spec else [],
    )


def _emit_boundary_event(
    run_id: str,
    bundle_id: str,
    spec: ToolSpec,
    args: dict[str, Any],
    context: dict[str, Any],
    result: BoundaryToolCallResult,
    policy: PolicyResult,
) -> None:
    probe_adapter.append_event(
        {
            "run_id": run_id,
            "domain_id": bundle_id,
            "timestamp": _now(),
            "event_type": "external_tool_boundary_call",
            "tool_name": spec.name,
            "policy_decision": policy.decision.value,
            "payload": {
                "mode": result.mode.value,
                "decision": result.decision,
                "capability_id": spec.capability_id or spec.name,
                "args_redacted": _redact(args),
                "context": _redact(context),
                "policy_reason": policy.reason,
                "policy_severity": policy.severity,
                "upstream_called": result.upstream_called,
                "upstream_status_code": result.upstream_status_code,
                "upstream_result_summary": _summarize(_redact(result.upstream_result)),
                "gateway_result_summary": _summarize(_redact(result.gateway_result)),
                "error": result.error,
                "error_code": (
                    result.error_code.value
                    if hasattr(result.error_code, "value")
                    else result.error_code
                ),
            },
        }
    )


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if any(part in key_text for part in _SENSITIVE_KEY_PARTS):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = _redact(item)
        return redacted
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _summarize(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    keys = ("ok", "status", "sent", "approved", "blocked", "error", "reason", "simulated")
    summary = {key: value[key] for key in keys if key in value}
    if summary:
        return summary
    return {"keys": sorted(value)[:12]}
