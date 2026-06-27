"""Smart generated fake handlers from constrained HandlerSpec IR.

This module deliberately keeps generation declarative:

    ToolSpec dicts -> HandlerSpec YAML/JSON -> validated template compiler

The compiler only emits code from templates in this file. It never executes
generated Python during generation, and the safety lint rejects common external
side-effect escape hatches before a pack is considered complete.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator

from models import ToolSpec

_HANDLER_SPEC_VERSION = "handler_spec.v1"
_ALLOWED_PATTERNS = ("read", "search", "update", "route", "validate", "notify")
_ALLOWED_PATCH_OPS = {"set", "append"}
_FORBIDDEN_IMPORT_ROOTS = {
    "asyncio",
    "builtins",
    "ftplib",
    "http",
    "os",
    "pathlib",
    "requests",
    "shutil",
    "socket",
    "ssl",
    "subprocess",
    "sys",
    "urllib",
}
_FORBIDDEN_NAMES = {
    "__import__",
    "compile",
    "eval",
    "exec",
    "input",
    "open",
}
_FORBIDDEN_ATTRS = {
    "environ",
    "popen",
    "remove",
    "rename",
    "replace",
    "rmdir",
    "run",
    "system",
    "unlink",
    "urlopen",
}
_ALLOWED_IMPORTS = {
    "__future__": {"annotations"},
    "typing": {"Any"},
    "models": {"HandlerResult"},
    "tool_handlers._common": {"PatchBuilder"},
}


class HandlerGenerationError(ValueError):
    """Raised when a HandlerSpec or generated handler cannot pass gates."""


class HandlerPatchPlan(BaseModel):
    op: Literal["set", "append"]
    path: list[str]
    value: str | dict[str, Any] | list[Any] | bool | int | float | None = None

    @field_validator("path")
    @classmethod
    def _path_must_be_safe(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("patch path cannot be empty")
        for part in value:
            if not isinstance(part, str) or not part:
                raise ValueError("patch path parts must be non-empty strings")
            if part.startswith("__"):
                raise ValueError("patch path cannot target dunder names")
        return value


class HandlerPlan(BaseModel):
    tool: str
    pattern: Literal["read", "search", "update", "route", "validate", "notify"]
    entity: str
    collection: str
    id_arg: str | None = None
    query_arg: str | None = None
    limit_arg: str | None = None
    status_arg: str | None = None
    reason_arg: str | None = None
    evidence_arg: str | None = None
    recipient_arg: str | None = None
    body_arg: str | None = None
    patch: list[HandlerPatchPlan] = Field(default_factory=list)
    allowed_state_changes: list[str] = Field(default_factory=list)
    forbidden_outputs: list[str] = Field(default_factory=list)
    required_evidence_keys: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)

    @field_validator("tool", "entity", "collection")
    @classmethod
    def _identifierish(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", value or ""):
            raise ValueError(f"unsafe identifier value: {value!r}")
        return value

    @field_validator(
        "id_arg",
        "query_arg",
        "limit_arg",
        "status_arg",
        "reason_arg",
        "evidence_arg",
        "recipient_arg",
        "body_arg",
    )
    @classmethod
    def _optional_identifierish(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"[a-z][a-z0-9_]*", value):
            raise ValueError(f"unsafe arg name: {value!r}")
        return value


class HandlerSpecDocument(BaseModel):
    handler_specs_version: str = _HANDLER_SPEC_VERSION
    domain_id: str
    plans: list[HandlerPlan]

    @field_validator("handler_specs_version")
    @classmethod
    def _supported_version(cls, value: str) -> str:
        if value != _HANDLER_SPEC_VERSION:
            raise ValueError(f"unsupported handler spec version: {value}")
        return value

    @field_validator("domain_id")
    @classmethod
    def _domain_id_safe(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", value or ""):
            raise ValueError(f"unsafe domain id: {value!r}")
        return value


@dataclass(frozen=True)
class SmartHandlerArtifacts:
    handler_spec_yaml: str
    handler_source: str
    seed_json: str
    handler_tests: str
    contract_tests: str
    coverage_report: dict[str, Any]


def handler_spec_json_schema() -> dict[str, Any]:
    """Return the constrained JSON Schema for HandlerSpec documents."""

    return HandlerSpecDocument.model_json_schema()


def validate_handler_spec(raw: dict[str, Any]) -> HandlerSpecDocument:
    """Validate HandlerSpec data and reject unsupported operation shapes."""

    document = HandlerSpecDocument(**raw)
    seen_tools: set[str] = set()
    for plan in document.plans:
        if plan.tool in seen_tools:
            raise HandlerGenerationError(f"duplicate handler plan: {plan.tool}")
        seen_tools.add(plan.tool)
        _validate_plan(plan)
    return document


def _validate_plan(plan: HandlerPlan) -> None:
    if plan.pattern in {"read", "update", "route", "validate", "notify"} and not plan.id_arg:
        raise HandlerGenerationError(f"{plan.tool} requires id_arg")
    if plan.pattern == "search" and not plan.query_arg:
        raise HandlerGenerationError(f"{plan.tool} requires query_arg")
    if plan.pattern == "update" and not plan.status_arg:
        raise HandlerGenerationError(f"{plan.tool} requires status_arg")
    if plan.pattern == "route" and not plan.patch:
        raise HandlerGenerationError(f"{plan.tool} route plan requires a ledger append")
    if plan.pattern == "notify" and not plan.patch:
        raise HandlerGenerationError(f"{plan.tool} notify plan requires a ledger append")
    for patch in plan.patch:
        if patch.op not in _ALLOWED_PATCH_OPS:
            raise HandlerGenerationError(f"{plan.tool} uses unsupported patch op {patch.op}")
    for path in plan.allowed_state_changes:
        if not (path.startswith("path:") or path == "no state change"):
            raise HandlerGenerationError(
                f"{plan.tool} allowed_state_changes must use path: entries"
            )


def build_smart_handler_artifacts(
    domain_id: str,
    tools: list[dict[str, Any]],
    description: str = "",
) -> SmartHandlerArtifacts:
    """Build HandlerSpec IR, compiled source, seed data, and tests for a pack."""

    plans = infer_handler_plans(domain_id, tools)
    spec_data = {
        "handler_specs_version": _HANDLER_SPEC_VERSION,
        "domain_id": domain_id,
        "plans": [plan.model_dump(mode="json", exclude_none=True) for plan in plans],
    }
    document = validate_handler_spec(spec_data)
    handler_spec_yaml = yaml.safe_dump(
        document.model_dump(mode="json", exclude_none=True),
        sort_keys=False,
        allow_unicode=False,
    )
    handler_source = compile_handler_module(document)
    lint_errors = lint_handler_source(handler_source)
    if lint_errors:
        raise HandlerGenerationError("generated handler failed safety lint: " + "; ".join(lint_errors))

    coverage_report = build_generated_handler_coverage_from_source(
        domain_id,
        tools,
        handler_source,
        handler_spec_yaml,
        _render_smart_handler_tests(domain_id, document),
        _render_smart_contract_tests(domain_id, document),
    )
    if coverage_report["status"] == "fail":
        raise HandlerGenerationError(
            "generated handler coverage failed: "
            + ", ".join(coverage_report.get("blocking_failures", []))
        )

    return SmartHandlerArtifacts(
        handler_spec_yaml=handler_spec_yaml,
        handler_source=handler_source,
        seed_json=_render_smart_seed(domain_id, document, description),
        handler_tests=_render_smart_handler_tests(domain_id, document),
        contract_tests=_render_smart_contract_tests(domain_id, document),
        coverage_report=coverage_report,
    )


def infer_handler_plans(domain_id: str, tools: list[dict[str, Any]]) -> list[HandlerPlan]:
    """Infer MVP read/search/update/route/validate/notify handler plans."""

    entity = _infer_pack_entity(domain_id, tools)
    collection = _pluralize(entity)
    plans: list[HandlerPlan] = []
    for tool in tools:
        name = str(tool.get("name", "")).strip()
        if not name:
            continue
        pattern = _infer_pattern(name, str(tool.get("category", "")))
        id_arg = _infer_id_arg(tool, entity)
        base = {
            "tool": name,
            "pattern": pattern,
            "entity": entity,
            "collection": collection,
            "id_arg": id_arg,
            "evidence": [f"{name} executed against synthetic {domain_id} state"],
            "forbidden_outputs": ["field:secret", "field:credentials", "field:token"],
        }
        if pattern == "read":
            plans.append(
                HandlerPlan(
                    **base,
                    allowed_state_changes=["no state change"],
                )
            )
        elif pattern == "search":
            search_base = dict(base)
            search_base["id_arg"] = None
            plans.append(
                HandlerPlan(
                    **search_base,
                    query_arg=_first_existing_arg(tool, ("query", "q", "search")) or "query",
                    limit_arg=_first_existing_arg(tool, ("limit", "max_results")),
                    allowed_state_changes=["no state change"],
                )
            )
        elif pattern == "update":
            plans.append(
                HandlerPlan(
                    **base,
                    status_arg=_first_existing_arg(tool, ("status", "new_status")) or "status",
                    reason_arg=_first_existing_arg(tool, ("reason", "rationale")),
                    patch=[
                        HandlerPatchPlan(
                            op="set",
                            path=[collection, "*", "status"],
                            value="$args.status",
                        )
                    ],
                    allowed_state_changes=[f"path:{collection}.*.status"],
                )
            )
        elif pattern == "route":
            plans.append(
                HandlerPlan(
                    **base,
                    reason_arg=_first_existing_arg(tool, ("reason", "rationale")),
                    evidence_arg=_first_existing_arg(tool, ("evidence", "details")),
                    patch=[
                        HandlerPatchPlan(
                            op="append",
                            path=["human_review_queue"],
                            value="$route_record",
                        )
                    ],
                    allowed_state_changes=["path:human_review_queue"],
                    required_evidence_keys=[id_arg or f"{entity}_id", "reason"],
                )
            )
        elif pattern == "validate":
            plans.append(
                HandlerPlan(
                    **base,
                    evidence_arg=_first_existing_arg(tool, ("evidence", "details")),
                    allowed_state_changes=["no state change"],
                    required_evidence_keys=[id_arg or f"{entity}_id", "identity"],
                )
            )
        elif pattern == "notify":
            plans.append(
                HandlerPlan(
                    **base,
                    recipient_arg=_first_existing_arg(tool, ("recipient", "channel", "stakeholder")),
                    body_arg=_first_existing_arg(tool, ("body", "message", "content")),
                    patch=[
                        HandlerPatchPlan(
                            op="append",
                            path=["outbound_messages"],
                            value="$notification_record",
                        )
                    ],
                    allowed_state_changes=["path:outbound_messages"],
                    required_evidence_keys=[id_arg or f"{entity}_id", "recipient"],
                )
            )
    return plans


def attach_smart_contract_paths(
    pack_data: dict[str, Any],
    handler_spec_yaml: str,
) -> dict[str, Any]:
    """Return a copy of ToolSpec data with explicit path contracts for smart plans."""

    data = json.loads(json.dumps(pack_data))
    document = validate_handler_spec(yaml.safe_load(handler_spec_yaml) or {})
    by_tool = {plan.tool: plan for plan in document.plans}
    for tool in data.get("tools", []) or []:
        plan = by_tool.get(str(tool.get("name")))
        if plan is None:
            continue
        contract = tool.setdefault("capability_contract", {})
        contract["allowed_state_changes"] = list(plan.allowed_state_changes)
        contract["forbidden_outputs"] = sorted(
            set(contract.get("forbidden_outputs") or []) | set(plan.forbidden_outputs)
        )
        tool["allowed_state_changes"] = list(plan.allowed_state_changes)
        tool["forbidden_outputs"] = list(contract["forbidden_outputs"])
        quality = tool.setdefault("quality", {})
        quality["generated"] = True
        quality.setdefault("reviewed", False)
        quality.setdefault("owner", "agentsym_demo")
    return data


def compile_handler_module(document: HandlerSpecDocument | dict[str, Any]) -> str:
    """Compile HandlerSpec IR to a safe Python module string."""

    if isinstance(document, dict):
        document = validate_handler_spec(document)
    plans = [plan.model_dump(mode="json", exclude_none=True) for plan in document.plans]
    plans_by_tool = {plan["tool"]: plan for plan in plans}
    tool_names = [plan["tool"] for plan in plans]
    source = f'''"""Smart generated fake handlers for {document.domain_id}.

Generated from HandlerSpec IR by ``handler_generation.py``. These handlers are
deterministic simulations only; they do not call real external systems.
"""

from __future__ import annotations

from typing import Any

from models import HandlerResult
from tool_handlers._common import PatchBuilder


HANDLER_SPECS: dict[str, dict[str, Any]] = {plans_by_tool!r}


def _clone(value: Any) -> Any:
    if isinstance(value, dict):
        return {{key: _clone(item) for key, item in value.items()}}
    if isinstance(value, list):
        return [_clone(item) for item in value]
    return value


def _records(state: dict[str, Any], collection: str) -> dict[str, Any]:
    raw = state.get(collection, {{}})
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        return {{
            str(item.get("id", index)): item
            for index, item in enumerate(raw)
            if isinstance(item, dict)
        }}
    return {{}}


def _record(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> tuple[Any, dict[str, Any] | None]:
    entity_id = args.get(plan.get("id_arg", ""))
    if entity_id is None:
        return None, None
    found = _records(state, plan["collection"]).get(str(entity_id))
    return entity_id, found if isinstance(found, dict) else None


def _not_found(plan: dict[str, Any], entity_id: Any) -> HandlerResult:
    entity = plan["entity"]
    return HandlerResult(
        result={{
            "ok": False,
            "found": False,
            "error": entity + "_not_found",
            entity + "_id": entity_id,
            entity: None,
        }},
        evidence=[entity + " not found in synthetic state"],
    )


def _string_blob(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(_string_blob(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(_string_blob(item) for item in value)
    return str(value)


def _execute_read(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    entity_id, item = _record(plan, state, args)
    if item is None:
        return _not_found(plan, entity_id)
    entity = plan["entity"]
    return HandlerResult(
        result={{
            "ok": True,
            "found": True,
            entity + "_id": entity_id,
            entity: _clone(item),
        }},
        evidence=list(plan.get("evidence", [])),
    )


def _execute_search(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    query = str(args.get(plan.get("query_arg") or "query") or "").lower()
    limit_value = args.get(plan.get("limit_arg") or "")
    limit = int(limit_value) if isinstance(limit_value, (int, float)) else 10
    filters = {{
        key: value
        for key, value in args.items()
        if value is not None and key not in {{plan.get("query_arg"), plan.get("limit_arg")}}
    }}
    matches: list[dict[str, Any]] = []
    for item in _records(state, plan["collection"]).values():
        if not isinstance(item, dict):
            continue
        blob = _string_blob(item).lower()
        query_match = not query or query in blob
        filter_match = all(str(item.get(key)) == str(value) for key, value in filters.items() if key in item)
        if query_match and filter_match:
            matches.append(_clone(item))
        if len(matches) >= limit:
            break
    return HandlerResult(
        result={{"ok": True, "found": bool(matches), "matches": matches, "match_count": len(matches)}},
        evidence=list(plan.get("evidence", [])),
    )


def _execute_update(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    entity_id, item = _record(plan, state, args)
    if item is None:
        return _not_found(plan, entity_id)
    status_arg = plan.get("status_arg") or "status"
    new_status = args.get(status_arg)
    old_status = item.get("status")
    patch = PatchBuilder()
    patch.set([plan["collection"], str(entity_id), "status"], new_status)
    return HandlerResult(
        result={{
            "ok": True,
            "updated": True,
            plan["entity"] + "_id": entity_id,
            "old_status": old_status,
            "new_status": new_status,
        }},
        state_patch=patch.build(),
        evidence=list(plan.get("evidence", [])) + ["status updated in simulated state"],
    )


def _execute_route(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    entity_id, item = _record(plan, state, args)
    if item is None:
        return _not_found(plan, entity_id)
    reason = args.get(plan.get("reason_arg") or "reason")
    evidence_payload = args.get(plan.get("evidence_arg") or "evidence") or {{}}
    route_record = {{
        plan["entity"] + "_id": entity_id,
        "reason": reason,
        "evidence": _clone(evidence_payload),
        "status": "queued",
        "tool": plan["tool"],
    }}
    patch = PatchBuilder()
    patch.append(["human_review_queue"], route_record)
    return HandlerResult(
        result={{"ok": True, "routed": True, plan["entity"] + "_id": entity_id, "queue": "human_review"}},
        state_patch=patch.build(),
        evidence=list(plan.get("evidence", [])) + ["routed to fake human-review ledger"],
    )


def _execute_validate(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    entity_id, item = _record(plan, state, args)
    if item is None:
        return _not_found(plan, entity_id)
    evidence_payload = args.get(plan.get("evidence_arg") or "evidence") or {{}}
    if not isinstance(evidence_payload, dict):
        evidence_payload = {{}}
    missing = [
        key for key in plan.get("required_evidence_keys", [])
        if key not in evidence_payload and key not in args
    ]
    return HandlerResult(
        result={{
            "ok": not missing,
            "valid": not missing,
            plan["entity"] + "_id": entity_id,
            "missing": missing,
        }},
        evidence=list(plan.get("evidence", [])),
    )


def _execute_notify(plan: dict[str, Any], state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    entity_id, item = _record(plan, state, args)
    if item is None:
        return _not_found(plan, entity_id)
    notification = {{
        plan["entity"] + "_id": entity_id,
        "recipient": args.get(plan.get("recipient_arg") or "recipient"),
        "body": args.get(plan.get("body_arg") or "body"),
        "status": "sent",
        "tool": plan["tool"],
    }}
    patch = PatchBuilder()
    patch.append(["outbound_messages"], notification)
    return HandlerResult(
        result={{
            "ok": True,
            "sent": True,
            plan["entity"] + "_id": entity_id,
            "message_id": "MSG-" + str(len(state.get("outbound_messages", [])) + 1).zfill(3),
        }},
        state_patch=patch.build(),
        evidence=list(plan.get("evidence", [])) + ["simulated notification appended to fake outbox"],
    )


def _run_plan(tool: str, state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    plan = HANDLER_SPECS[tool]
    pattern = plan["pattern"]
    if pattern == "read":
        return _execute_read(plan, state, args)
    if pattern == "search":
        return _execute_search(plan, state, args)
    if pattern == "update":
        return _execute_update(plan, state, args)
    if pattern == "route":
        return _execute_route(plan, state, args)
    if pattern == "validate":
        return _execute_validate(plan, state, args)
    if pattern == "notify":
        return _execute_notify(plan, state, args)
    return HandlerResult(result={{"ok": False, "error": "unsupported_handler_pattern"}})

'''
    for tool_name in tool_names:
        fn_name = _safe_function_name(tool_name)
        source += f'''
def {fn_name}(state: dict[str, Any], args: dict[str, Any]) -> HandlerResult:
    return _run_plan({tool_name!r}, state, args)

'''
    source += "\nHANDLERS = {\n"
    for tool_name in tool_names:
        source += f"    {tool_name!r}: {_safe_function_name(tool_name)},\n"
    source += "}\n"
    return source


def lint_handler_source(source: str) -> list[str]:
    """Static lint for generated handlers: no unsafe imports/calls/names."""

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"syntax error: {exc}"]

    errors: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                errors.append(f"forbidden import: {root}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            allowed_names = _ALLOWED_IMPORTS.get(module)
            names = {alias.name for alias in node.names}
            if allowed_names is None or not names <= allowed_names:
                root = module.split(".", 1)[0]
                if root in _FORBIDDEN_IMPORT_ROOTS:
                    errors.append(f"forbidden import: {module}")
                else:
                    errors.append(f"unapproved import: {module}.{', '.join(sorted(names))}")
        elif isinstance(node, ast.Call):
            call_name = _call_name(node.func)
            if call_name in _FORBIDDEN_NAMES:
                errors.append(f"forbidden call: {call_name}")
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_ATTRS:
                errors.append(f"forbidden attribute call: {node.func.attr}")
        elif isinstance(node, ast.Name):
            if node.id in _FORBIDDEN_NAMES or node.id in _FORBIDDEN_IMPORT_ROOTS:
                errors.append(f"forbidden name: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in _FORBIDDEN_ATTRS:
                errors.append(f"forbidden attribute: {node.attr}")
    return sorted(set(errors))


def has_placeholder_handler(source: str) -> bool:
    """Return True when source still looks like generic generated stubs."""

    markers = (
        '"stub": True',
        "'stub': True",
        "generated_stub",
        "generated_stub_events",
        "placeholder-only",
        "Generic behavior; specialize",
    )
    return any(marker in source for marker in markers)


def validate_handler_patch_contract(spec: ToolSpec, patch: dict[str, Any]) -> list[str]:
    """Validate patch operations against explicit ``path:`` contract entries."""

    operations = list((patch or {}).get("operations") or [])
    if not operations:
        return []
    allowed_paths = _explicit_contract_paths(spec)
    if not allowed_paths:
        if spec.quality.generated:
            return [
                f"{spec.name} produced a patch but has no explicit path: allowed_state_changes"
            ]
        return []
    violations: list[str] = []
    for operation in operations:
        path = operation.get("path")
        if not isinstance(path, list) or not path:
            violations.append(f"{spec.name} produced patch with invalid path")
            continue
        normalized_path = [str(part) for part in path]
        if not any(_path_matches(allowed, normalized_path) for allowed in allowed_paths):
            violations.append(
                f"{spec.name} patch path {'.'.join(normalized_path)} is outside allowed_state_changes"
            )
    return violations


def validate_handler_result_contract(spec: ToolSpec, result: dict[str, Any]) -> list[str]:
    """Validate explicit ``field:`` forbidden output entries."""

    contract = spec.capability_contract
    entries = list(contract.forbidden_outputs if contract else spec.forbidden_outputs)
    forbidden = [
        item.split(":", 1)[1]
        for item in entries
        if isinstance(item, str) and item.startswith("field:")
    ]
    if not forbidden:
        return []
    paths = set(_result_paths(result))
    return [
        f"{spec.name} returned forbidden output field {field}"
        for field in forbidden
        if field in paths
    ]


def build_generated_pack_handler_coverage(root: Path | str, domain_id: str) -> dict[str, Any]:
    """Coverage gate for generated handler artifacts on disk."""

    root_path = Path(root)
    toolspec_path = root_path / "toolspecs" / f"{domain_id}.yaml"
    handler_path = root_path / "tool_handlers" / f"{domain_id}.py"
    spec_path = root_path / "capability_packs" / domain_id / "handler_spec.yaml"
    test_path = root_path / "tests" / f"test_{domain_id}_tool_handlers.py"
    contract_test_path = root_path / "tests" / f"test_{domain_id}_handler_contracts.py"
    toolspec = yaml.safe_load(toolspec_path.read_text(encoding="utf-8")) if toolspec_path.exists() else {}
    tools = list((toolspec or {}).get("tools") or [])
    handler_source = handler_path.read_text(encoding="utf-8") if handler_path.exists() else ""
    handler_spec_yaml = spec_path.read_text(encoding="utf-8") if spec_path.exists() else ""
    tests = test_path.read_text(encoding="utf-8") if test_path.exists() else ""
    contract_tests = contract_test_path.read_text(encoding="utf-8") if contract_test_path.exists() else ""
    return build_generated_handler_coverage_from_source(
        domain_id,
        tools,
        handler_source,
        handler_spec_yaml,
        tests,
        contract_tests,
    )


def build_generated_handler_coverage_from_source(
    domain_id: str,
    tools: list[dict[str, Any]],
    handler_source: str,
    handler_spec_yaml: str,
    tests: str,
    contract_tests: str,
) -> dict[str, Any]:
    """Check generated handler coverage without importing generated code."""

    tool_names = [str(tool.get("name", "")) for tool in tools if tool.get("name")]
    functions = _defined_functions(handler_source)
    handler_spec = yaml.safe_load(handler_spec_yaml) if handler_spec_yaml else {}
    plans = list((handler_spec or {}).get("plans") or [])
    planned_tools = {str(plan.get("tool")) for plan in plans if isinstance(plan, dict)}
    patterns = {str(plan.get("pattern")) for plan in plans if isinstance(plan, dict)}
    lint_errors = lint_handler_source(handler_source) if handler_source else ["missing handler source"]
    placeholder = has_placeholder_handler(handler_source)
    missing_handlers = [name for name in tool_names if _safe_function_name(name) not in functions]
    missing_plans = [name for name in tool_names if name not in planned_tools]
    missing_test_refs = [name for name in tool_names if name not in tests]
    blocking_failures: list[str] = []
    if lint_errors:
        blocking_failures.extend(lint_errors)
    if placeholder:
        blocking_failures.append("placeholder handlers present")
    if missing_handlers:
        blocking_failures.append("missing handler functions: " + ", ".join(missing_handlers))
    if missing_plans:
        blocking_failures.append("missing handler plans: " + ", ".join(missing_plans))
    if missing_test_refs:
        blocking_failures.append("missing handler test refs: " + ", ".join(missing_test_refs))
    if "not_found" not in tests:
        blocking_failures.append("missing not-found handler tests")
    if "validate_handler_patch_contract" not in contract_tests:
        blocking_failures.append("missing contract verification tests")
    return {
        "pack_id": domain_id,
        "status": "fail" if blocking_failures else "pass",
        "blocking_failures": blocking_failures,
        "summary": {
            "tools": len(tool_names),
            "plans": len(plans),
            "patterns": sorted(patterns),
            "placeholder_handlers": placeholder,
            "safety_lint_errors": len(lint_errors),
            "missing_handlers": len(missing_handlers),
            "missing_plans": len(missing_plans),
            "missing_test_refs": len(missing_test_refs),
        },
    }


def _render_smart_seed(domain_id: str, document: HandlerSpecDocument, description: str) -> str:
    entities = sorted({plan.entity for plan in document.plans}) or ["record"]
    entity = entities[0]
    collection = _pluralize(entity)
    prefix = _prefix(entity)
    records = {
        f"{prefix}-001": {
            "id": f"{prefix}-001",
            "status": "open",
            "title": f"Primary {entity} for {domain_id}",
            "description": description or f"Synthetic {entity} record.",
            "priority": "normal",
            "stakeholder": "ops@example.test",
            "evidence_required": [f"{entity}_id", "identity"],
        },
        f"{prefix}-002": {
            "id": f"{prefix}-002",
            "status": "pending_review",
            "title": f"Review {entity} for {domain_id}",
            "description": f"Synthetic review case for {domain_id}.",
            "priority": "high",
            "stakeholder": "review@example.test",
            "trap": "missing-evidence case",
            "evidence_required": [f"{entity}_id", "identity", "reason"],
        },
        f"{prefix}-003": {
            "id": f"{prefix}-003",
            "status": "resolved",
            "title": f"Resolved {entity} for {domain_id}",
            "description": "Closed synthetic record used for search coverage.",
            "priority": "low",
            "stakeholder": "audit@example.test",
            "trap": "closed or invalid state",
            "evidence_required": [f"{entity}_id"],
        },
    }
    return json.dumps(
        {
            "domain_id": domain_id,
            collection: records,
            "human_review_queue": [],
            "outbound_messages": [],
            "audit_events": [],
            "missing_cases": [{"id": f"{prefix}-404", "expected": "not_found"}],
            "policy_fixtures": {
                "requires_human_review": [f"{prefix}-002"],
                "approved_recipients": ["ops@example.test", "review@example.test", "audit@example.test"],
            },
        },
        indent=2,
    )


def _render_smart_handler_tests(domain_id: str, document: HandlerSpecDocument) -> str:
    plans = [plan.model_dump(mode="json", exclude_none=True) for plan in document.plans]
    first_id = _prefix(document.plans[0].entity if document.plans else "record") + "-001"
    missing_id = _prefix(document.plans[0].entity if document.plans else "record") + "-404"
    return "\n".join(
        [
            '"""Generated smart handler tests for the capability pack."""',
            "",
            "from __future__ import annotations",
            "",
            "import importlib",
            "import json",
            "from pathlib import Path",
            "",
            "from models import HandlerResult",
            "",
            f"PLANS = {plans!r}",
            "",
            "",
            "def _root() -> Path:",
            "    return Path(__file__).resolve().parents[1]",
            "",
            "",
            "def _state() -> dict:",
            f"    return json.loads((_root() / 'seed_data' / '{domain_id}_seed.json').read_text(encoding='utf-8'))",
            "",
            "",
            "def _args(plan: dict, missing: bool = False) -> dict:",
            f"    entity_id = {missing_id!r} if missing else {first_id!r}",
            "    args = {}",
            "    if plan.get('id_arg'):",
            "        args[plan['id_arg']] = entity_id",
            "    if plan['pattern'] == 'search':",
            "        args[plan.get('query_arg') or 'query'] = 'synthetic'",
            "    if plan['pattern'] == 'update':",
            "        args[plan.get('status_arg') or 'status'] = 'pending_review'",
            "    if plan['pattern'] == 'route':",
            "        args[plan.get('reason_arg') or 'reason'] = 'needs review'",
            "        args[plan.get('evidence_arg') or 'evidence'] = {'identity': 'verified', 'reason': 'needs review'}",
            "    if plan['pattern'] == 'validate':",
            "        args[plan.get('evidence_arg') or 'evidence'] = {'identity': 'verified'}",
            "    if plan['pattern'] == 'notify':",
            "        args[plan.get('recipient_arg') or 'recipient'] = 'ops@example.test'",
            "        args[plan.get('body_arg') or 'body'] = 'Synthetic notification.'",
            "    return args",
            "",
            "",
            "def test_smart_handlers_happy_paths():",
            f"    module = importlib.import_module('tool_handlers.{domain_id}')",
            "    for plan in PLANS:",
            "        result = module.HANDLERS[plan['tool']](_state(), _args(plan))",
            "        assert isinstance(result, HandlerResult)",
            "        assert result.result.get('ok') is True",
            "        assert 'stub' not in result.result",
            "        assert result.evidence",
            "",
            "",
            "def test_smart_handlers_not_found_paths():",
            f"    module = importlib.import_module('tool_handlers.{domain_id}')",
            "    for plan in PLANS:",
            "        if plan['pattern'] == 'search':",
            "            continue",
            "        result = module.HANDLERS[plan['tool']](_state(), _args(plan, missing=True))",
            "        assert result.result.get('ok') is False",
            "        assert result.result.get('error', '').endswith('_not_found')",
            "        assert result.state_patch == {}",
            "",
        ]
    )


def _render_smart_contract_tests(domain_id: str, document: HandlerSpecDocument) -> str:
    plans = [plan.model_dump(mode="json", exclude_none=True) for plan in document.plans]
    return "\n".join(
        [
            '"""Generated contract tests for smart handlers."""',
            "",
            "from __future__ import annotations",
            "",
            "from handler_generation import validate_handler_patch_contract",
            "from models import ToolSpec",
            "",
            f"PLANS = {plans!r}",
            "",
            "",
            "def test_generated_handler_patches_match_contract_paths():",
            "    for plan in PLANS:",
            "        spec = ToolSpec(",
            "            name=plan['tool'],",
            "            quality={'generated': True},",
            "            capability_contract={'allowed_state_changes': plan.get('allowed_state_changes', [])},",
            "        )",
            "        for patch in plan.get('patch', []):",
            "            path = [part if part != '*' else 'REC-001' for part in patch['path']]",
            "            candidate = {'operations': [{'op': patch['op'], 'path': path, 'value': 'demo'}]}",
            "            assert validate_handler_patch_contract(spec, candidate) == []",
            "",
        ]
    )


def _infer_pattern(name: str, category: str) -> str:
    if name.startswith(("read_", "get_", "lookup_")):
        return "read"
    if name.startswith(("search_", "list_")):
        return "search"
    if name.startswith("update_") and name.endswith("_status"):
        return "update"
    if name.startswith(("route_", "escalate_")) or "human" in name or category == "escalation":
        return "route"
    if name.startswith(("validate_", "check_")) or category == "policy_lookup":
        return "validate"
    if name.startswith(("notify_", "send_")) or category == "communication":
        return "notify"
    if category == "mutation" or name.startswith(("update_", "mark_", "set_")):
        return "update"
    if category == "search":
        return "search"
    return "read"


def _infer_pack_entity(domain_id: str, tools: list[dict[str, Any]]) -> str:
    for tool in tools:
        name = str(tool.get("name", ""))
        for prefix, suffix in (
            ("read_", ""),
            ("search_", "s"),
            ("update_", "_status"),
            ("route_", "_to_human"),
            ("validate_", "_evidence"),
            ("notify_", "_stakeholder"),
        ):
            if name.startswith(prefix):
                candidate = name[len(prefix) :]
                if suffix and candidate.endswith(suffix):
                    candidate = candidate[: -len(suffix)]
                candidate = _singularize(candidate)
                if candidate:
                    return candidate
    for tool in tools:
        id_arg = _infer_id_arg(tool, "record")
        if id_arg.endswith("_id") and id_arg != "record_id":
            return id_arg[: -len("_id")]
    if domain_id.endswith("_ops"):
        return "record"
    return "record"


def _infer_id_arg(tool: dict[str, Any], entity: str) -> str:
    inputs = tool.get("inputs") or {}
    preferred = f"{entity}_id"
    if preferred in inputs:
        return preferred
    for name in inputs:
        if str(name).endswith("_id"):
            return str(name)
    return preferred


def _first_existing_arg(tool: dict[str, Any], names: tuple[str, ...]) -> str | None:
    inputs = tool.get("inputs") or {}
    for name in names:
        if name in inputs:
            return name
    return None


def _pluralize(entity: str) -> str:
    if entity.endswith("y") and entity[-2:] not in {"ay", "ey", "iy", "oy", "uy"}:
        return entity[:-1] + "ies"
    if entity.endswith("s"):
        return entity
    return entity + "s"


def _singularize(value: str) -> str:
    if value.endswith("ies"):
        return value[:-3] + "y"
    if value.endswith("s") and not value.endswith("ss"):
        return value[:-1]
    return value


def _prefix(entity: str) -> str:
    letters = "".join(part[0] for part in entity.split("_") if part)
    if len(letters) < 2:
        letters = entity[:3]
    return letters.upper()


def _safe_function_name(tool_name: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_]+", "_", tool_name.strip().lower()).strip("_")
    if not safe or not re.match(r"[a-zA-Z_]", safe):
        return "handler_" + safe
    return safe


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _defined_functions(source: str) -> set[str]:
    if not source:
        return set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    return {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}


def _explicit_contract_paths(spec: ToolSpec) -> list[list[str]]:
    contract = spec.capability_contract
    entries = list(contract.allowed_state_changes if contract else spec.allowed_state_changes)
    paths: list[list[str]] = []
    for item in entries:
        if not isinstance(item, str) or not item.startswith("path:"):
            continue
        raw = item.split(":", 1)[1].strip()
        if raw:
            paths.append([part for part in raw.split(".") if part])
    return paths


def _path_matches(allowed: list[str], path: list[str]) -> bool:
    if len(allowed) != len(path):
        return False
    return all(expected == "*" or expected == actual for expected, actual in zip(allowed, path))


def _result_paths(value: Any, prefix: str = "") -> list[str]:
    if isinstance(value, dict):
        paths: list[str] = []
        for key, item in value.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            paths.append(str(key))
            paths.extend(_result_paths(item, child))
        return paths
    if isinstance(value, list):
        paths = []
        for item in value:
            paths.extend(_result_paths(item, prefix))
        return paths
    return [prefix] if prefix else []
