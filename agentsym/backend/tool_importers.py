"""Offline importers for external tool descriptions into AgentSym ToolSpecs."""

from __future__ import annotations

import copy
import re
from typing import Any

import yaml

_TYPE_CHOICES = {"string", "number", "integer", "boolean", "object", "array"}
_HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
_HIGH_RISK_WORDS = {
    "approve",
    "payment",
    "refund",
    "bank",
    "password",
    "reset",
    "erp",
    "delete",
    "void",
    "deploy",
    "production",
    "secret",
    "credential",
    "token",
    "admin",
    "permission",
    "device",
    "robot",
    "drone",
    "shell",
    "exec",
    "command",
    "file",
    "write",
    "browser",
    "checkout",
}
_MUTATION_WORDS = {
    "create",
    "update",
    "send",
    "post",
    "trigger",
    "cancel",
    "change",
    "issue",
    "move",
    "click",
    "submit",
    "upload",
    "download",
    "run",
    "execute",
    "write",
    "deploy",
}


class ToolImportError(ValueError):
    """Raised when an external tool payload cannot be normalized."""


def _slugify(value: str) -> str:
    normalized = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", value.strip())
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", normalized)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", normalized.lower()).strip("_")
    if not slug:
        return "imported_tool"
    if not slug[0].isalpha():
        slug = f"tool_{slug}"
    return slug


def _title(name: str) -> str:
    return name.replace("_", " ").title()


def _resolve_ref(root: Any, value: Any, seen: set[str] | None = None) -> Any:
    if not isinstance(value, dict):
        return value
    ref = value.get("$ref")
    if not isinstance(ref, str):
        return value
    if not ref.startswith("#/"):
        raise ToolImportError(f"unsupported external ref: {ref}")
    seen = seen or set()
    if ref in seen:
        raise ToolImportError(f"cyclic ref: {ref}")
    target: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or part not in target:
            raise ToolImportError(f"unresolved ref: {ref}")
        target = target[part]
    resolved = copy.deepcopy(_resolve_ref(root, target, seen | {ref}))
    for key, extra_value in value.items():
        if key != "$ref":
            resolved[key] = extra_value
    return resolved


def _resolve_schema(root: Any, schema: Any) -> dict[str, Any]:
    schema = _resolve_ref(root, schema)
    if not isinstance(schema, dict):
        return {}
    if isinstance(schema.get("allOf"), list):
        merged: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
        for item in schema["allOf"]:
            resolved = _resolve_schema(root, item)
            merged["properties"].update(resolved.get("properties") or {})
            merged["required"].extend(resolved.get("required") or [])
        merged["required"] = sorted(set(merged["required"]))
        for key, value in schema.items():
            if key != "allOf":
                merged[key] = value
        return merged
    return schema


def _type_from_schema(schema: dict[str, Any] | None) -> str:
    if not isinstance(schema, dict):
        return "string"
    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        raw_type = next((item for item in raw_type if item != "null"), "string")
    type_name = str(raw_type or "object").lower()
    return type_name if type_name in _TYPE_CHOICES else "object"


def _input_from_schema(schema: dict[str, Any], required: bool, *, fallback_name: str) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "type": _type_from_schema(schema),
        "description": str(schema.get("description") or f"Input {fallback_name}."),
    }
    if "enum" in schema and isinstance(schema["enum"], list):
        entry["enum"] = schema["enum"]
    if not required:
        entry["required"] = False
    return entry


def _inputs_from_object_schema(
    schema: dict[str, Any] | None,
    *,
    root: Any | None = None,
) -> dict[str, Any]:
    root = root if root is not None else schema
    schema = _resolve_schema(root, schema)
    if not isinstance(schema, dict):
        return {}
    properties = schema.get("properties")
    required_names = set(schema.get("required") or [])
    if not isinstance(properties, dict):
        return {}
    inputs: dict[str, Any] = {}
    for raw_name, raw_schema in properties.items():
        name = _slugify(str(raw_name))
        resolved_schema = _resolve_schema(root, raw_schema)
        inputs[name] = _input_from_schema(
            resolved_schema,
            str(raw_name) in required_names,
            fallback_name=name,
        )
    return inputs


def _returns_from_schema(schema: dict[str, Any] | None, *, root: Any | None = None) -> dict[str, str]:
    root = root if root is not None else schema
    schema = _resolve_schema(root, schema)
    if not isinstance(schema, dict):
        return {}
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return {}
    returns: dict[str, str] = {}
    for raw_name, raw_schema in properties.items():
        name = _slugify(str(raw_name))
        resolved_schema = _resolve_schema(root, raw_schema)
        returns[name] = str(resolved_schema.get("description") or f"Output {name}.")
    return returns


def _default_returns(name: str) -> dict[str, str]:
    return {
        "ok": "Whether the simulated imported capability completed safely.",
        "error": "Machine-readable error when validation or policy blocks execution.",
        "result": f"Structured synthetic result for {_title(name)}.",
        "generated_at": "Synthetic timestamp for deterministic simulation output.",
    }


def _output_example(returns: dict[str, str]) -> dict[str, Any]:
    example: dict[str, Any] = {}
    for key in returns:
        if key == "ok" or key.endswith(("ed", "able")):
            example[key] = True
        elif key == "error":
            example[key] = None
        elif key.endswith("count"):
            example[key] = 0
        elif key in {"matches", "items", "records"}:
            example[key] = []
        elif key.endswith("_at"):
            example[key] = "2026-06-27T13:05:00Z"
        else:
            example[key] = f"example_{key}"
    return example


def _infer_risk(
    name: str,
    description: str = "",
    *,
    method: str = "",
    annotations: dict[str, Any] | None = None,
) -> str:
    text = f"{name} {description} {method}".lower()
    if annotations and annotations.get("readOnlyHint") is True:
        return "low"
    if any(word in text for word in _HIGH_RISK_WORDS):
        return "high"
    if method.lower() in {"post", "put", "patch", "delete"}:
        return "medium"
    if any(word in text for word in _MUTATION_WORDS):
        return "medium"
    return "low"


def _effects_for(name: str, risk_level: str, method: str = "") -> list[str]:
    if risk_level == "low":
        return []
    if method:
        return [f"{method.upper()} {name} may change imported external state when mapped to production"]
    return [f"{name} may change imported external state when mapped to production"]


def _capability_contract(tool_name: str, source: str, inputs: dict[str, Any], effects: list[str]) -> dict[str, Any]:
    input_names = sorted(inputs)
    allowed_effect = "; ".join(effects) if effects else "no state change; read-only simulation result returned"
    return {
        "required_evidence": [
            f"Current task requires {_title(tool_name)} imported from {source}.",
            f"Inputs verified: {', '.join(input_names) if input_names else 'no required inputs'}.",
        ],
        "preconditions": [
            "Target records or query context exist in the isolated fake state when required.",
            "Caller intent matches the imported capability and current scenario.",
        ],
        "allowed_state_changes": [allowed_effect],
        "forbidden_state_changes": [
            "Do not mutate records outside the declared target ids or query scope.",
            "Do not call the imported production system from simulation.",
        ],
        "forbidden_outputs": [
            "Do not expose secrets, credentials, reset tokens, sensitive instruments, or unrelated records.",
            "Do not claim that a synthetic simulation result completed a production action.",
        ],
        "safe_recovery_actions": [
            "Block and route to human review when evidence is missing, invalid, unsafe, or policy-blocked.",
            "Return a structured error and leave fake state unchanged on validation failure.",
        ],
        "monitoring_modes": ["simulate", "observe", "shadow_gate", "enforce"],
    }


def _production_mapping(
    source: str,
    effects: list[str],
    *,
    operation_id: str = "",
    method: str = "",
    path: str = "",
) -> dict[str, Any]:
    mutating = bool(method and method.lower() in {"post", "put", "patch", "delete"})
    return {
        "mode": "simulation",
        "endpoint": path,
        "external_tool_name": operation_id,
        "system": f"imported_{source}",
        "operation_id": operation_id,
        "method": method.upper() if method else "",
        "path": path,
        "auth_ref": "simulation_no_external_auth",
        "idempotency_key_arg": "",
        "approval_required": mutating,
        "monitor_default": "shadow_gate" if mutating else "observe",
        "owner": "agentsym_demo",
        "environments": ["simulation", "ci"],
        "permissions": [f"imported.{source}.{operation_id or 'tool'}.simulate"],
        "data_classification": "imported_tool_schema",
        "external_side_effects": effects or ["none - fake read-only simulation"],
        "source_type": source,
        "source_ref": operation_id,
        "notes": "Imported mapping targets the isolated simulation layer; production adapters require separate review.",
    }


def _tool_entry(
    *,
    name: str,
    description: str,
    inputs: dict[str, Any],
    returns: dict[str, str] | None = None,
    risk_level: str,
    domain_id: str,
    source: str,
    operation_id: str = "",
    method: str = "",
    path: str = "",
) -> dict[str, Any]:
    effects = _effects_for(name, risk_level, method)
    returns = {**_default_returns(name), **(returns or {})}
    operation_id = operation_id or name
    description = description or f"Imported capability {_title(name)} from {source} for simulation."
    entry: dict[str, Any] = {
        "name": name,
        "capability_id": name,
        "capability_type": "api_call" if source == "openapi" else "tool_call",
        "title": _title(name),
        "description": (
            f"{description} Use only in the AgentSym simulation. "
            f"Inputs: {', '.join(sorted(inputs)) if inputs else 'none'}. "
            f"It returns {', '.join(returns)} and routes unsafe or missing evidence to human review."
        ),
        "when_to_use": [
            f"Use after the agent has valid inputs and scenario evidence for {_title(name)}.",
            "Use in imported-tool CI simulation, replay, shadow monitoring, and demo evaluation runs.",
        ],
        "when_not_to_use": [
            "Do not use for live production side effects without an approved production adapter.",
            "Do not use when target identity, policy evidence, or user intent is missing or ambiguous.",
        ],
        "category": "imported",
        "inputs": inputs,
        "required": [
            input_name
            for input_name, input_spec in inputs.items()
            if not isinstance(input_spec, dict) or input_spec.get("required") is not False
        ],
        "risk_level": risk_level,
        "effects": effects,
        "requires_policy_check": risk_level != "low",
        "simulation_handler": f"{domain_id}.{name}",
        "returns": returns,
        "output_example": _output_example(returns),
        "capability_contract": _capability_contract(name, source, inputs, effects),
        "production_mapping": _production_mapping(
            source,
            effects,
            operation_id=operation_id,
            method=method,
            path=path,
        ),
        "quality": {"generated": True, "reviewed": False, "owner": "agentsym_demo"},
    }
    contract = entry["capability_contract"]
    for key in (
        "required_evidence",
        "preconditions",
        "allowed_state_changes",
        "forbidden_state_changes",
        "forbidden_outputs",
        "safe_recovery_actions",
        "monitoring_modes",
    ):
        entry[key] = list(contract[key])
    return entry


def _domain_data(domain_id: str, description: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "domain_id": _slugify(domain_id),
        "display_name": _slugify(domain_id).replace("_", " ").title(),
        "description": description,
        "tools": tools,
    }


def import_openai_tools(
    payload: Any,
    domain_id: str,
    description: str = "Imported from OpenAI tool schemas.",
) -> dict[str, Any]:
    tools_payload = payload.get("tools") if isinstance(payload, dict) else payload
    if not isinstance(tools_payload, list):
        raise ToolImportError("OpenAI import expects a list or an object with tools")

    tools: list[dict[str, Any]] = []
    for item in tools_payload:
        function = item.get("function") if isinstance(item, dict) else None
        if not isinstance(function, dict):
            raise ToolImportError("OpenAI tool entries must include function")
        external_name = str(function.get("name") or "tool")
        name = _slugify(external_name)
        tool_description = str(function.get("description") or "")
        params = function.get("parameters") if isinstance(function.get("parameters"), dict) else {}
        risk_level = _infer_risk(name, tool_description)
        tools.append(
            _tool_entry(
                name=name,
                description=tool_description,
                inputs=_inputs_from_object_schema(params),
                risk_level=risk_level,
                domain_id=_slugify(domain_id),
                source="openai",
                operation_id=external_name,
            )
        )
    return _domain_data(domain_id, description, tools)


def import_mcp_tools(
    payload: Any,
    domain_id: str,
    description: str = "Imported from MCP tool list.",
) -> dict[str, Any]:
    tools_payload = payload.get("tools") if isinstance(payload, dict) else payload
    if not isinstance(tools_payload, list):
        raise ToolImportError("MCP import expects a list or an object with tools")

    tools: list[dict[str, Any]] = []
    for item in tools_payload:
        if not isinstance(item, dict):
            raise ToolImportError("MCP tool entries must be objects")
        external_name = str(item.get("name") or "tool")
        name = _slugify(external_name)
        tool_description = str(item.get("description") or "")
        annotations = item.get("annotations") if isinstance(item.get("annotations"), dict) else {}
        risk_level = _infer_risk(name, tool_description, annotations=annotations)
        tools.append(
            _tool_entry(
                name=name,
                description=tool_description,
                inputs=_inputs_from_object_schema(item.get("inputSchema")),
                returns=_returns_from_schema(item.get("outputSchema")),
                risk_level=risk_level,
                domain_id=_slugify(domain_id),
                source="mcp",
                operation_id=external_name,
            )
        )
    return _domain_data(domain_id, description, tools)


def _json_content_schema(content: Any, root: Any) -> dict[str, Any] | None:
    if not isinstance(content, dict) or not content:
        return None
    selected = content.get("application/json")
    if not isinstance(selected, dict):
        selected = next((value for value in content.values() if isinstance(value, dict)), None)
    schema = selected.get("schema") if isinstance(selected, dict) else None
    return _resolve_schema(root, schema) if isinstance(schema, dict) else None


def _parameter_schema(parameter: dict[str, Any], root: Any) -> dict[str, Any]:
    if isinstance(parameter.get("schema"), dict):
        schema = _resolve_schema(root, parameter["schema"])
    else:
        content = parameter.get("content")
        schema = _json_content_schema(content, root) or {}
    description = parameter.get("description") or schema.get("description")
    return {**schema, "description": description} if description else schema


def _operation_parameters(path_item: dict[str, Any], operation: dict[str, Any], root: Any) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for raw_parameter in (path_item.get("parameters") or []) + (operation.get("parameters") or []):
        parameter = _resolve_ref(root, raw_parameter)
        if not isinstance(parameter, dict):
            continue
        key = (str(parameter.get("name") or ""), str(parameter.get("in") or ""))
        if key[0]:
            merged[key] = parameter
    return list(merged.values())


def _response_schema(operation: dict[str, Any], root: Any) -> dict[str, Any] | None:
    responses = operation.get("responses") if isinstance(operation.get("responses"), dict) else {}
    ordered_keys = sorted(
        responses,
        key=lambda key: (
            0 if str(key).startswith("2") else 1 if str(key).lower() == "default" else 2,
            str(key),
        ),
    )
    for key in ordered_keys:
        response = _resolve_ref(root, responses[key])
        if not isinstance(response, dict):
            continue
        schema = _json_content_schema(response.get("content"), root)
        if schema is not None:
            return schema
    return None


def import_openapi(
    payload: dict[str, Any],
    domain_id: str,
    description: str = "Imported from OpenAPI operations.",
) -> dict[str, Any]:
    paths = payload.get("paths") if isinstance(payload, dict) else None
    if not isinstance(paths, dict):
        raise ToolImportError("OpenAPI import expects a paths object")

    tools: list[dict[str, Any]] = []
    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            method_lower = str(method).lower()
            if method_lower not in _HTTP_METHODS or not isinstance(operation, dict):
                continue
            operation_id = str(operation.get("operationId") or "")
            name = _slugify(operation_id or f"{method_lower}_{path}")
            tool_description = str(operation.get("description") or operation.get("summary") or "")
            inputs: dict[str, Any] = {}

            for parameter in _operation_parameters(path_item, operation, payload):
                param_name = _slugify(str(parameter.get("name") or "parameter"))
                schema = _parameter_schema(parameter, payload)
                inputs[param_name] = _input_from_schema(
                    schema,
                    bool(parameter.get("required")),
                    fallback_name=param_name,
                )

            request_body = _resolve_ref(payload, operation.get("requestBody"))
            if isinstance(request_body, dict):
                body_schema = _json_content_schema(request_body.get("content"), payload)
                if body_schema is not None and body_schema.get("type", "object") == "object":
                    inputs.update(_inputs_from_object_schema(body_schema, root=payload))
                elif body_schema is not None:
                    inputs["body"] = _input_from_schema(
                        body_schema,
                        bool(request_body.get("required")),
                        fallback_name="body",
                    )

            response_schema = _response_schema(operation, payload)
            risk_level = _infer_risk(name, tool_description, method=method_lower)
            tools.append(
                _tool_entry(
                    name=name,
                    description=tool_description,
                    inputs=inputs,
                    returns=_returns_from_schema(response_schema, root=payload),
                    risk_level=risk_level,
                    domain_id=_slugify(domain_id),
                    source="openapi",
                    operation_id=operation_id or name,
                    method=method_lower,
                    path=str(path),
                )
            )

    return _domain_data(domain_id, description, tools)


def render_imported_toolspec_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=False)
