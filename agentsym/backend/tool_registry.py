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
from models import ToolErrorCode, ToolInputSpec, ToolSpec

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


def _to_spec(entry: dict[str, Any]) -> ToolSpec:
    inputs, input_details = _normalize_inputs(entry.get("inputs", {}) or {})
    return ToolSpec(
        name=entry["name"],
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
    )


def get_tool_spec(domain_id: str, tool_name: str) -> ToolSpec | None:
    return _load_domain(domain_id).get(tool_name)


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
                "description": spec.description,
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
            }
        )
    return tools


def _input_json_schema(detail: ToolInputSpec) -> dict[str, Any]:
    schema: dict[str, Any] = {}
    if detail.type in _JSON_SCHEMA_TYPES:
        schema["type"] = detail.type
    if detail.description:
        schema["description"] = detail.description
    if detail.enum is not None:
        schema["enum"] = detail.enum
    return schema


def _parameters_schema(spec: ToolSpec) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for name, input_type in spec.inputs.items():
        detail = spec.input_details.get(name) or ToolInputSpec(type=input_type)
        properties[name] = _input_json_schema(detail)
    return {
        "type": "object",
        "properties": properties,
        "required": required_args(spec),
        "additionalProperties": False,
    }


def _json_schema_for_tool(spec: ToolSpec) -> dict[str, Any]:
    schema = _parameters_schema(spec)
    schema["title"] = spec.name
    schema["description"] = spec.description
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


def export_schema(domain_id: str, fmt: str = "openai") -> Any:
    """Export tool schemas for external/demo agents.

    ``fmt="openai"`` returns a list of OpenAI function-calling tool definitions.
    ``fmt="json_schema"`` returns raw per-tool JSON Schemas keyed by tool name.
    """
    normalized_fmt = (fmt or "openai").strip().lower()
    specs = _load_domain(domain_id).values()

    if normalized_fmt == "openai":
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

    raise ValueError(f"unsupported_schema_format: {fmt}")
