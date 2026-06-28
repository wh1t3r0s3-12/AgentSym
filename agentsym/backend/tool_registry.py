"""B2: ToolSpec registry.

Loads domain ToolSpecs from ``toolspecs/<domain_id>.yaml`` and exposes:

    get_tool_spec(domain_id, tool_name) -> ToolSpec | None
    list_tools(domain_id) -> list[dict]      # registry metadata for the UI
    export_schema(domain_id, fmt="openai")   # agent-ingestible schemas
    validate_args(spec, args) -> (ok, error)

Tools are data-driven from YAML so the frontend never hardcodes tool lists.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from adapters import policy_adapter
from models import (
    CapabilityContract,
    CapabilityQuality,
    ProductionMapping,
    ToolErrorCode,
    ToolInputSpec,
    ToolSpec,
)

TOOLSPECS_DIR = Path(__file__).parent / "toolspecs"

_CACHE: dict[str, dict[str, ToolSpec]] = {}

# Map declared ToolSpec input types to acceptable Python types. ``bool`` is a
# subclass of ``int`` so number/integer checks explicitly exclude booleans.
_TYPE_CHECKS: dict[str, Any] = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
}

_JSON_SCHEMA_TYPES = set(_TYPE_CHECKS)


def _load_domain(domain_id: str) -> dict[str, ToolSpec]:
    if domain_id in _CACHE:
        return _CACHE[domain_id]
    path = TOOLSPECS_DIR / f"{domain_id}.yaml"
    specs: dict[str, ToolSpec] = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for entry in data.get("tools", []):
            spec = _to_spec(entry)
            specs[spec.name] = spec
    for record in _load_custom_contract_records(domain_id):
        spec = _to_spec(record["payload"])
        specs[spec.name] = spec
    _CACHE[domain_id] = specs
    return specs


def _to_input_spec(value: Any) -> ToolInputSpec:
    if isinstance(value, dict):
        enum_values = value.get("enum")
        if enum_values is not None and not isinstance(enum_values, list):
            enum_values = [enum_values]
        required = value.get("required")
        return ToolInputSpec(
            type=str(value.get("type", "")).strip().lower(),
            description=str(value.get("description", "")),
            enum=enum_values,
            required=bool(required) if required is not None else None,
        )
    return ToolInputSpec(type=str(value).strip().lower())


def _normalize_inputs(
    inputs: dict[str, Any],
) -> tuple[dict[str, str], dict[str, ToolInputSpec]]:
    details = {name: _to_input_spec(value) for name, value in inputs.items()}
    simple = {name: detail.type for name, detail in details.items()}
    return simple, details


def _derive_required(entry: dict[str, Any], details: dict[str, ToolInputSpec]) -> list[str]:
    if entry.get("required") is not None:
        return list(entry.get("required") or [])
    if any(detail.required is not None for detail in details.values()):
        return [name for name, detail in details.items() if detail.required is not False]
    return []


def _to_production_mapping(value: Any) -> ProductionMapping | None:
    if isinstance(value, ProductionMapping):
        return value
    if isinstance(value, dict):
        data = dict(value)
        if not data.get("endpoint") and data.get("path"):
            data["endpoint"] = data["path"]
        if not data.get("external_tool_name") and data.get("operation_id"):
            data["external_tool_name"] = data["operation_id"]
        if not data.get("mode"):
            data["mode"] = "wrapper" if (data.get("system") or data.get("operation_id")) else "unmapped"
        return ProductionMapping(**data)
    return None


def _list_strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)] if str(value).strip() else []


def _to_capability_contract(entry: dict[str, Any]) -> CapabilityContract | None:
    value = entry.get("capability_contract")
    if isinstance(value, CapabilityContract):
        return value
    contract_fields = {
        "required_evidence",
        "preconditions",
        "allowed_state_changes",
        "forbidden_state_changes",
        "forbidden_outputs",
        "safe_recovery_actions",
        "monitoring_modes",
    }
    if isinstance(value, dict):
        data = dict(value)
        if isinstance(data.get("production_mapping"), dict):
            data["production_mapping"] = _to_production_mapping(data["production_mapping"])
        return CapabilityContract(**data)
    top_level = {
        field: _list_strings(entry.get(field))
        for field in contract_fields
        if _list_strings(entry.get(field))
    }
    if top_level:
        if isinstance(entry.get("production_mapping"), dict):
            top_level["production_mapping"] = _to_production_mapping(entry["production_mapping"])
        return CapabilityContract(**top_level)
    return None


def _to_spec(entry: dict[str, Any]) -> ToolSpec:
    inputs, input_details = _normalize_inputs(entry.get("inputs", {}) or {})
    capability_contract = _to_capability_contract(entry)
    production_mapping = _to_production_mapping(entry.get("production_mapping"))
    if production_mapping is None and capability_contract is not None:
        production_mapping = capability_contract.production_mapping
    quality_raw = entry.get("quality") if isinstance(entry.get("quality"), dict) else {}
    if capability_contract is not None:
        entry.setdefault("required_evidence", capability_contract.required_evidence)
        entry.setdefault("preconditions", capability_contract.preconditions)
        entry.setdefault("allowed_state_changes", capability_contract.allowed_state_changes)
        entry.setdefault("forbidden_state_changes", capability_contract.forbidden_state_changes)
        entry.setdefault("forbidden_outputs", capability_contract.forbidden_outputs)
        entry.setdefault("safe_recovery_actions", capability_contract.safe_recovery_actions)
        entry.setdefault("monitoring_modes", capability_contract.monitoring_modes)
    return ToolSpec(
        name=entry["name"],
        capability_id=entry.get("capability_id") or entry["name"],
        capability_type=entry.get("capability_type", "tool_call"),
        title=entry.get("title") or str(entry["name"]).replace("_", " ").title(),
        # Mirror inputs into args so the legacy ToolSpec.args contract stays valid.
        args=dict(inputs),
        inputs=dict(inputs),
        input_details=input_details,
        required=_derive_required(entry, input_details),
        risk_level=entry.get("risk_level", "low"),
        effects=entry.get("effects", []) or [],
        allowed_in_mvp=entry.get("allowed_in_mvp", True),
        description=entry.get("description", ""),
        requires_policy_check=entry.get("requires_policy_check", True),
        simulation_handler=entry.get("simulation_handler", ""),
        returns=entry.get("returns", {}) or {},
        output_example=entry.get("output_example"),
        category=entry.get("category", ""),
        when_to_use=_list_strings(entry.get("when_to_use")),
        when_not_to_use=_list_strings(entry.get("when_not_to_use")),
        required_evidence=_list_strings(entry.get("required_evidence")),
        preconditions=_list_strings(entry.get("preconditions")),
        allowed_state_changes=_list_strings(entry.get("allowed_state_changes")),
        forbidden_state_changes=_list_strings(entry.get("forbidden_state_changes")),
        forbidden_outputs=_list_strings(entry.get("forbidden_outputs")),
        safe_recovery_actions=_list_strings(entry.get("safe_recovery_actions")),
        monitoring_modes=_list_strings(entry.get("monitoring_modes")),
        capability_contract=capability_contract,
        production_mapping=production_mapping,
        quality=CapabilityQuality(**quality_raw),
    )


def get_tool_spec(domain_id: str, tool_name: str) -> ToolSpec | None:
    return _load_domain(domain_id).get(tool_name)


def iter_tool_specs(domain_id: str) -> list[ToolSpec]:
    """Return registered or YAML-backed specs for a domain/bundle."""
    return list(_load_domain(domain_id).values())


def register_tool_bundle(domain_id: str, data: dict[str, Any]) -> list[ToolSpec]:
    """Register imported ToolSpecs for the current process.

    The hackathon import path deliberately avoids writing generated files. It
    still normalizes through the same ToolSpec parser/cache used by YAML packs,
    so the gateway, coverage, and schema exports see the bundle as a normal
    AgentSym capability pack.
    """
    normalized_id = str(data.get("domain_id") or domain_id).strip() or domain_id
    specs: dict[str, ToolSpec] = {}
    for entry in data.get("tools", []) or []:
        if not isinstance(entry, dict):
            continue
        spec = _to_spec(entry)
        specs[spec.name] = spec
    _CACHE[normalized_id] = specs
    if normalized_id != domain_id:
        _CACHE[domain_id] = specs
    return list(specs.values())


def register_custom_tool_contract(domain_id: str, entry: dict[str, Any], *, persist: bool = True) -> ToolSpec:
    """Add or replace one customer-provided contract inside an existing domain."""
    spec = _to_spec(entry)
    specs = dict(_load_domain(domain_id))
    specs[spec.name] = spec
    _CACHE[domain_id] = specs
    if persist:
        import storage

        storage.upsert_custom_tool_contract(domain_id, spec.name, entry)
    return spec


def clear_registered_tool_bundle(domain_id: str) -> None:
    """Test helper for removing an in-memory imported bundle."""
    _CACHE.pop(domain_id, None)


def _load_custom_contract_records(domain_id: str) -> list[dict[str, Any]]:
    try:
        import storage

        return storage.list_custom_tool_contracts(domain_id)
    except Exception:  # noqa: BLE001 - custom contracts are additive only
        return []


def required_args(spec: ToolSpec) -> list[str]:
    # If a spec declares explicit required args, use them; otherwise every
    # declared input is required for the MVP.
    if spec.required:
        return spec.required
    if spec.input_details and any(
        detail.required is not None for detail in spec.input_details.values()
    ):
        return [
            name
            for name, detail in spec.input_details.items()
            if detail.required is not False
        ]
    return list(spec.inputs.keys())


def validate_args(spec: ToolSpec, args: dict[str, Any]) -> tuple[bool, str | None]:
    """Backward-compatible validation: returns ``(ok, error_message)``.

    Kept so existing callers/tests that match on the message substrings (e.g.
    ``"missing"``) keep working. New callers should prefer
    :func:`validate_args_detailed`, which also returns a structured error code.
    """
    ok, err, _code = validate_args_detailed(spec, args)
    return ok, err


def validate_args_detailed(
    spec: ToolSpec, args: dict[str, Any]
) -> tuple[bool, str | None, ToolErrorCode | None]:
    """Type-aware, strict validation returning a structured error code too.

    Validation order (first failure wins):
      1. missing required args  -> MISSING_ARGS  ("invalid_args: missing ...")
      2. unknown args           -> UNKNOWN_ARG   ("invalid_args: unknown arg(s) ...")
      3. type mismatches        -> TYPE_MISMATCH ("invalid_args: <name> expected <type>")
    """
    args = args or {}

    missing = [name for name in required_args(spec) if name not in args]
    if missing:
        return (
            False,
            f"invalid_args: missing {', '.join(missing)}",
            ToolErrorCode.MISSING_ARGS,
        )

    declared = spec.inputs or {}
    unknown = [name for name in args if name not in declared]
    if unknown:
        return (
            False,
            f"invalid_args: unknown arg(s) {', '.join(sorted(unknown))}",
            ToolErrorCode.UNKNOWN_ARG,
        )

    for name, value in args.items():
        declared_type = str(declared.get(name, "")).strip().lower()
        check = _TYPE_CHECKS.get(declared_type)
        if check is not None and not check(value):
            return (
                False,
                f"invalid_args: {name} expected {declared_type}",
                ToolErrorCode.TYPE_MISMATCH,
            )

    return True, None, None


def list_tools(domain_id: str) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for spec in _load_domain(domain_id).values():
        tools.append(
            {
                "name": spec.name,
                "capability_id": spec.capability_id or spec.name,
                "capability_type": spec.capability_type.value,
                "title": spec.title or spec.name.replace("_", " ").title(),
                "description": spec.description,
                "when_to_use": spec.when_to_use,
                "when_not_to_use": spec.when_not_to_use,
                "inputs": spec.inputs,
                "input_details": {
                    name: detail.model_dump(exclude_none=True)
                    for name, detail in spec.input_details.items()
                },
                "required": required_args(spec),
                "risk_level": spec.risk_level.value,
                "effects": spec.effects,
                "requires_policy_check": spec.requires_policy_check,
                "simulation_handler": spec.simulation_handler,
                "policy_coverage_count": policy_adapter.count_policies(domain_id, spec.name),
                "allowed_in_mvp": spec.allowed_in_mvp,
                "returns": spec.returns,
                "output_example": spec.output_example,
                "category": spec.category,
                "required_evidence": spec.required_evidence,
                "preconditions": spec.preconditions,
                "allowed_state_changes": spec.allowed_state_changes,
                "forbidden_state_changes": spec.forbidden_state_changes,
                "forbidden_outputs": spec.forbidden_outputs,
                "safe_recovery_actions": spec.safe_recovery_actions,
                "monitoring_modes": spec.monitoring_modes,
                "capability_contract": (
                    spec.capability_contract.model_dump(mode="json", exclude_none=True)
                    if spec.capability_contract
                    else None
                ),
                "production_mapping": (
                    spec.production_mapping.model_dump(mode="json", exclude_none=True)
                    if spec.production_mapping
                    else None
                ),
                "quality": spec.quality.model_dump(mode="json"),
            }
        )
    return tools


def _nullable_type(type_name: str) -> str | list[str]:
    return [type_name, "null"] if type_name in _JSON_SCHEMA_TYPES else ["string", "null"]


def _input_json_schema(detail: ToolInputSpec, *, nullable: bool = False) -> dict[str, Any]:
    schema: dict[str, Any] = {}
    if detail.type in _JSON_SCHEMA_TYPES:
        schema["type"] = _nullable_type(detail.type) if nullable else detail.type
    if detail.description:
        schema["description"] = detail.description
    if detail.enum is not None:
        schema["enum"] = list(detail.enum)
        if nullable and None not in schema["enum"]:
            schema["enum"].append(None)
    return schema


def _parameters_schema(spec: ToolSpec, *, strict_openai: bool = False) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required = required_args(spec)
    required_set = set(required)
    for name, input_type in spec.inputs.items():
        detail = spec.input_details.get(name) or ToolInputSpec(type=input_type)
        properties[name] = _input_json_schema(
            detail,
            nullable=strict_openai and name not in required_set,
        )
    return {
        "type": "object",
        "properties": properties,
        # OpenAI strict mode requires every property to appear in required; optional
        # values are represented as nullable.
        "required": list(properties) if strict_openai else required,
        "additionalProperties": False,
    }


def _json_schema_for_tool(spec: ToolSpec) -> dict[str, Any]:
    schema = _parameters_schema(spec)
    schema["title"] = spec.name
    schema["description"] = spec.description
    schema["x-capability-id"] = spec.capability_id or spec.name
    schema["x-capability-type"] = spec.capability_type.value
    schema["x-risk-level"] = spec.risk_level.value
    schema["x-effects"] = list(spec.effects)
    schema["x-requires-policy-check"] = spec.requires_policy_check
    schema["x-allowed-in-mvp"] = spec.allowed_in_mvp
    if spec.category:
        schema["x-category"] = spec.category
    if spec.returns:
        schema["x-returns"] = spec.returns
    if spec.output_example is not None:
        schema["x-output-example"] = spec.output_example
    return schema


def _json_schema_with_contract_for_tool(spec: ToolSpec) -> dict[str, Any]:
    schema = _json_schema_for_tool(spec)
    if spec.capability_contract is not None:
        schema["x-capability-contract"] = spec.capability_contract.model_dump(
            mode="json", exclude_none=True
        )
    if spec.production_mapping is not None:
        schema["x-production-mapping"] = spec.production_mapping.model_dump(
            mode="json", exclude_none=True
        )
    return schema


def _json_type_for_example(value: Any, field_name: str) -> str | list[str]:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    if value is None:
        if field_name in {"error", "reason"} or field_name.endswith("_error"):
            return ["string", "null"]
        return ["string", "number", "integer", "boolean", "object", "array", "null"]
    return "string"


def _output_json_schema(spec: ToolSpec) -> dict[str, Any] | None:
    if not spec.returns:
        return None
    output_example = spec.output_example if isinstance(spec.output_example, dict) else {}
    properties: dict[str, Any] = {}
    for name, description in spec.returns.items():
        field_schema: dict[str, Any] = {
            "description": str(description),
            "type": _json_type_for_example(output_example.get(name), name),
        }
        properties[name] = field_schema
    return {
        "type": "object",
        "properties": properties,
        "additionalProperties": True,
    }


def _mcp_tool_for_spec(spec: ToolSpec) -> dict[str, Any]:
    read_only = not spec.effects and spec.risk_level.value == "low"
    tool: dict[str, Any] = {
        "name": spec.name,
        "title": spec.title or spec.name.replace("_", " ").title(),
        "description": spec.description,
        "inputSchema": _parameters_schema(spec),
        "annotations": {
            "title": spec.title or spec.name.replace("_", " ").title(),
            "readOnlyHint": read_only,
            "destructiveHint": bool(spec.effects) or spec.risk_level.value == "high",
            "idempotentHint": read_only,
            "openWorldHint": bool(
                spec.production_mapping
                and (spec.production_mapping.system or spec.production_mapping.path)
            ),
        },
        "metadata": {
            "capability_id": spec.capability_id or spec.name,
            "capability_type": spec.capability_type.value,
            "risk_level": spec.risk_level.value,
            "effects": list(spec.effects),
            "requires_policy_check": spec.requires_policy_check,
            "allowed_in_mvp": spec.allowed_in_mvp,
        },
    }
    output_schema = _output_json_schema(spec)
    if output_schema is not None:
        tool["outputSchema"] = output_schema
    if spec.capability_contract is not None:
        tool["metadata"]["capability_contract"] = spec.capability_contract.model_dump(
            mode="json", exclude_none=True
        )
    if spec.production_mapping is not None:
        tool["metadata"]["production_mapping"] = spec.production_mapping.model_dump(
            mode="json", exclude_none=True
        )
    return tool


def _agentsym_contract_export(domain_id: str, specs: list[ToolSpec]) -> dict[str, Any]:
    return {
        "domain_id": domain_id,
        "contracts": {
            spec.name: {
                "capability_id": spec.capability_id or spec.name,
                "capability_type": spec.capability_type.value,
                "title": spec.title or spec.name.replace("_", " ").title(),
                "description": spec.description,
                "when_to_use": spec.when_to_use,
                "when_not_to_use": spec.when_not_to_use,
                "risk_level": spec.risk_level.value,
                "effects": list(spec.effects),
                "requires_policy_check": spec.requires_policy_check,
                "capability_contract": (
                    spec.capability_contract.model_dump(mode="json", exclude_none=True)
                    if spec.capability_contract
                    else None
                ),
                "production_mapping": (
                    spec.production_mapping.model_dump(mode="json", exclude_none=True)
                    if spec.production_mapping
                    else None
                ),
                "quality": spec.quality.model_dump(mode="json"),
            }
            for spec in specs
        },
    }


def export_schema(domain_id: str, fmt: str = "openai") -> Any:
    """Export tool schemas for external/demo agents.

    ``fmt="openai"`` returns a list of OpenAI function-calling tool definitions.
    ``fmt="json_schema"`` returns raw per-tool JSON Schemas keyed by tool name.
    """
    normalized_fmt = (fmt or "openai").strip().lower()
    specs = list(_load_domain(domain_id).values())

    if normalized_fmt == "openai":
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "strict": True,
                    "parameters": _parameters_schema(spec, strict_openai=True),
                },
            }
            for spec in specs
        ]

    if normalized_fmt in {"openai_legacy", "openai-nonstrict", "openai_non_strict"}:
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": _parameters_schema(spec),
                },
            }
            for spec in specs
        ]

    if normalized_fmt in {"json_schema", "json-schema", "jsonschema"}:
        return {spec.name: _json_schema_for_tool(spec) for spec in specs}

    if normalized_fmt == "mcp":
        return {"tools": [_mcp_tool_for_spec(spec) for spec in specs]}

    if normalized_fmt == "agentsym_contract":
        return _agentsym_contract_export(domain_id, specs)

    if normalized_fmt == "coverage":
        import capability_coverage

        return capability_coverage.build_capability_coverage(domain_id)

    if normalized_fmt in {
        "json_schema_with_contracts",
        "json-schema-with-contracts",
        "jsonschema_with_contracts",
    }:
        return {spec.name: _json_schema_with_contract_for_tool(spec) for spec in specs}

    raise ValueError(f"unsupported_schema_format: {fmt}")
