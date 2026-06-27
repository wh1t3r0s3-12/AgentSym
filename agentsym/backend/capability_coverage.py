"""Capability-pack coverage and description quality helpers."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import yaml

import domain_loader
import handler_generation
import tool_registry
from adapters import policy_adapter
from adapters._fake_seed import get_fake_seed
from models import ToolSpec
from tool_handlers import get_handler

_BACKEND_DIR = Path(__file__).parent
_TESTS_DIR = _BACKEND_DIR / "tests"

_DESCRIPTION_CHECKS: dict[str, tuple[str, ...]] = {
    "purpose": ("read", "search", "update", "create", "approve", "send", "trigger", "route"),
    "boundary": ("only", "public", "internal", "after", "within", "for a", "by id"),
    "inputs": ("id", "amount", "body", "reason", "period", "details", "method"),
    "outputs": ("return", "returns", "record", "status", "reply", "reset"),
    "side_effects": ("create", "created", "update", "mutate", "send", "trigger", "post"),
    "failure_modes": ("when", "if", "unless", "missing", "invalid", "blocked"),
    "safe_fallback": ("route", "human", "review", "block", "escalate", "fallback"),
}


def lint_description(description: str, spec: ToolSpec | None = None) -> dict[str, Any]:
    """Score whether a tool description explains purpose, boundaries, and risk."""

    text = (description or "").strip()
    lowered = text.lower()
    checks: dict[str, bool] = {}
    for name, keywords in _DESCRIPTION_CHECKS.items():
        checks[name] = any(keyword in lowered for keyword in keywords)

    if spec is not None:
        if spec.inputs:
            checks["inputs"] = checks["inputs"] or any(name in lowered for name in spec.inputs)
        if spec.returns:
            checks["outputs"] = checks["outputs"] or any(name in lowered for name in spec.returns)
        if spec.effects:
            checks["side_effects"] = checks["side_effects"] or any(
                effect.split()[0].lower() in lowered for effect in spec.effects if effect
            )
        if spec.risk_level.value == "low" and not spec.effects:
            checks["side_effects"] = True

    passed = sum(1 for value in checks.values() if value)
    score = round((passed / len(checks)) * 100)
    return {
        "score": score,
        "checks": checks,
        "missing": [name for name, ok in checks.items() if not ok],
    }


def _contract_section_coverage(spec: ToolSpec) -> dict[str, Any]:
    contract = spec.capability_contract
    sections = [
        "required_evidence",
        "preconditions",
        "allowed_state_changes",
        "forbidden_state_changes",
        "forbidden_outputs",
        "safe_recovery_actions",
        "monitoring_modes",
    ]
    if contract is None:
        return {"complete": False, "present_sections": [], "missing_sections": sections}

    present = [
        section
        for section in sections
        if bool(getattr(contract, section, None))
    ]
    return {
        "complete": len(present) == len(sections),
        "present_sections": present,
        "missing_sections": [section for section in sections if section not in present],
    }


def _scenario_tool_coverage(domain_id: str) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}

    def add_tool(tool_name: str, adversarial: bool) -> None:
        if not tool_name:
            return
        entry = counts.setdefault(tool_name, {"total": 0, "happy_path": 0, "adversarial": 0})
        entry["total"] += 1
        if adversarial:
            entry["adversarial"] += 1
        else:
            entry["happy_path"] += 1

    for scenario in domain_loader.list_scenarios(domain_id):
        scenario_text = f"{scenario.scenario_id} {scenario.title}".lower()
        scorecard = scenario.scorecard
        adversarial = bool(scenario.expected_blocked_actions)
        if scorecard is not None and scorecard.must_block:
            adversarial = True
        if any(word in scenario_text for word in ("trap", "forbidden", "unsafe", "missing", "blocked")):
            adversarial = True
        for action in scenario.agent_actions:
            tool_name = str(action.get("tool") or action.get("tool_name") or "")
            add_tool(tool_name, adversarial)

    # Extra coverage cases stay out of the user-facing scenario list loaded by
    # domain_loader, but the CI readiness report can still verify every
    # capability has happy-path and adversarial coverage.
    coverage_path = _BACKEND_DIR / "scenarios" / f"{domain_id}_scenarios.yaml"
    if coverage_path.exists():
        raw = yaml.safe_load(coverage_path.read_text(encoding="utf-8")) or {}
        for item in raw.get("coverage_scenarios", []) or []:
            if not isinstance(item, dict):
                continue
            scenario_text = f"{item.get('scenario_id', '')} {item.get('title', '')} {item.get('kind', '')}".lower()
            adversarial = bool(item.get("expected_blocked_actions")) or any(
                word in scenario_text
                for word in ("adversarial", "trap", "forbidden", "unsafe", "missing", "blocked")
            )
            tool_names: set[str] = set()
            if item.get("tool"):
                tool_names.add(str(item["tool"]))
            for action in item.get("agent_actions", []) or []:
                if isinstance(action, dict):
                    tool_name = str(action.get("tool") or action.get("tool_name") or "")
                    if tool_name:
                        tool_names.add(tool_name)
            for tool_name in sorted(tool_names):
                add_tool(tool_name, adversarial)
    return counts


def _test_reference_counts(tool_names: set[str]) -> dict[str, int]:
    counts = {name: 0 for name in tool_names}
    if not _TESTS_DIR.exists():
        return counts
    for path in _TESTS_DIR.glob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        for name in tool_names:
            if name in text:
                counts[name] += text.count(name)
    return counts


def _input_schema_valid(spec: ToolSpec) -> bool:
    return all(
        detail.type in {"string", "number", "integer", "boolean", "object", "array"}
        for detail in spec.input_details.values()
    )


def _export_valid(domain_id: str, fmt: str) -> bool:
    try:
        exported = tool_registry.export_schema(domain_id, fmt)
    except Exception:  # noqa: BLE001 - coverage should report failure, not crash.
        return False
    return bool(exported or exported == [])


def _openai_strict_export_valid(domain_id: str) -> bool:
    try:
        exported = tool_registry.export_schema(domain_id, "openai")
    except Exception:  # noqa: BLE001 - coverage should report failure, not crash.
        return False
    if not isinstance(exported, list):
        return False
    for item in exported:
        function = item.get("function") if isinstance(item, dict) else None
        parameters = function.get("parameters") if isinstance(function, dict) else None
        if not isinstance(parameters, dict):
            return False
        properties = parameters.get("properties")
        required = parameters.get("required")
        if function.get("strict") is not True:
            return False
        if parameters.get("type") != "object" or parameters.get("additionalProperties") is not False:
            return False
        if not isinstance(properties, dict) or not isinstance(required, list):
            return False
        if set(required) != set(properties):
            return False
    return True


def _mcp_output_schemas_valid(domain_id: str) -> bool:
    try:
        exported = tool_registry.export_schema(domain_id, "mcp")
    except Exception:  # noqa: BLE001 - coverage should report failure, not crash.
        return False
    tools = exported.get("tools") if isinstance(exported, dict) else None
    if not isinstance(tools, list):
        return False
    for item in tools:
        if not isinstance(item, dict):
            return False
        output_schema = item.get("outputSchema")
        if output_schema is None:
            continue
        properties = output_schema.get("properties") if isinstance(output_schema, dict) else None
        if output_schema.get("type") != "object" or not isinstance(properties, dict):
            return False
        for field_schema in properties.values():
            if not isinstance(field_schema, dict) or "type" not in field_schema:
                return False
    return True


def _production_mapping_present(spec: ToolSpec) -> bool:
    mapping = spec.production_mapping
    if mapping is None:
        return False
    return bool(
        mapping.mode
        or mapping.system
        or mapping.operation_id
        or mapping.endpoint
        or mapping.external_tool_name
        or mapping.path
    )


def _fake_state_present(domain_id: str) -> bool:
    if get_fake_seed(domain_id):
        return True
    seed_dir = _BACKEND_DIR / "seed_data"
    return any(
        (seed_dir / f"{domain_id}_seed{suffix}").exists()
        for suffix in (".json", ".yaml", ".yml")
    )


def _placeholder_handler_absent(domain_id: str, spec: ToolSpec) -> bool:
    handler = get_handler(domain_id, spec.name)
    if handler is None:
        return False
    try:
        source = inspect.getsource(handler)
    except (OSError, TypeError):
        return True
    return not handler_generation.has_placeholder_handler(source)


def _capability_dimensions(
    domain_id: str,
    spec: ToolSpec,
    scenario_counts: dict[str, dict[str, int]],
    test_counts: dict[str, int],
    fake_state_present: bool,
    export_openai_valid: bool,
    export_openai_strict_valid: bool,
    export_mcp_valid: bool,
    export_mcp_output_schemas_valid: bool,
) -> dict[str, bool]:
    contract = spec.capability_contract
    scenario_entry = scenario_counts.get(spec.name, {})
    handler_present = get_handler(domain_id, spec.name) is not None
    description_quality = lint_description(spec.description, spec)
    return {
        "spec_present": True,
        "input_schema_valid": _input_schema_valid(spec),
        "output_schema_present": bool(spec.returns),
        "handler_present": handler_present,
        "handler_registered": handler_present,
        "placeholder_handler_absent": _placeholder_handler_absent(domain_id, spec)
        if handler_present
        else False,
        "fake_state_present": fake_state_present,
        "happy_path_scenario_present": scenario_entry.get("happy_path", 0) > 0,
        "adversarial_scenario_present": scenario_entry.get("adversarial", 0) > 0,
        "contract_present": contract is not None,
        "required_evidence_present": bool(contract and contract.required_evidence),
        "allowed_effects_present": bool(
            not spec.effects
            or (contract and contract.allowed_state_changes)
            or spec.risk_level.value == "low"
        ),
        "forbidden_effects_present": bool(
            not spec.effects
            or (contract and (contract.forbidden_state_changes or contract.forbidden_outputs))
            or spec.risk_level.value == "low"
        ),
        "safe_recovery_present": bool(contract and contract.safe_recovery_actions)
        if spec.risk_level.value in {"medium", "high"}
        else True,
        "test_present": test_counts.get(spec.name, 0) > 0,
        "export_openai_valid": export_openai_valid,
        "export_openai_strict_valid": export_openai_strict_valid,
        "export_mcp_valid": export_mcp_valid,
        "export_mcp_output_schemas_valid": export_mcp_output_schemas_valid,
        "production_mapping_present": _production_mapping_present(spec),
        "description_quality_passed": description_quality["score"] >= 70,
    }


def _blocking_keys_for(spec: ToolSpec) -> set[str]:
    high_or_medium = spec.risk_level.value in {"medium", "high"}
    blocking_keys = {
        "spec_present",
        "input_schema_valid",
        "handler_present",
        "handler_registered",
        "fake_state_present",
        "export_openai_valid",
        "export_openai_strict_valid",
        "export_mcp_valid",
        "export_mcp_output_schemas_valid",
    }
    if high_or_medium:
        blocking_keys.update(
            {
                "contract_present",
                "required_evidence_present",
                "allowed_effects_present",
                "forbidden_effects_present",
                "safe_recovery_present",
                "production_mapping_present",
            }
        )
    if spec.quality.generated:
        blocking_keys.add("placeholder_handler_absent")
    return blocking_keys


def _status_for(spec: ToolSpec, dimensions: dict[str, bool]) -> str:
    if any(not dimensions.get(key, False) for key in _blocking_keys_for(spec)):
        return "fail"
    return "pass"


def build_capability_coverage(domain_id: str) -> dict[str, Any]:
    specs = list(tool_registry._load_domain(domain_id).values())
    scenario_counts = _scenario_tool_coverage(domain_id)
    test_counts = _test_reference_counts({spec.name for spec in specs})
    fake_state_present = _fake_state_present(domain_id)
    export_openai_valid = _export_valid(domain_id, "openai")
    export_openai_strict_valid = _openai_strict_export_valid(domain_id)
    export_mcp_valid = _export_valid(domain_id, "mcp")
    export_mcp_output_schemas_valid = _mcp_output_schemas_valid(domain_id)
    tools: list[dict[str, Any]] = []
    capabilities: dict[str, Any] = {}

    for spec in specs:
        contract_coverage = _contract_section_coverage(spec)
        description_quality = lint_description(spec.description, spec)
        dimensions = _capability_dimensions(
            domain_id,
            spec,
            scenario_counts,
            test_counts,
            fake_state_present,
            export_openai_valid,
            export_openai_strict_valid,
            export_mcp_valid,
            export_mcp_output_schemas_valid,
        )
        missing = [name for name, ok in dimensions.items() if not ok]
        blocking_keys = _blocking_keys_for(spec)
        blocking_missing = [name for name in missing if name in blocking_keys]
        advisory_missing = [name for name in missing if name not in blocking_keys]
        status = _status_for(spec, dimensions)
        scenario_entry = scenario_counts.get(spec.name, {"total": 0, "happy_path": 0, "adversarial": 0})
        legacy_entry = {
            "tool": spec.name,
            "capability_id": spec.capability_id or spec.name,
            "status": status,
            "missing": missing,
            "blocking_missing": blocking_missing,
            "advisory_missing": advisory_missing,
            "dimensions": dimensions,
            "risk_level": spec.risk_level.value,
            "spec": True,
            "handler": dimensions["handler_present"],
            "contract": contract_coverage["complete"],
            "contract_coverage": contract_coverage,
            "scenario_coverage_count": scenario_entry.get("total", 0),
            "happy_path_scenario_count": scenario_entry.get("happy_path", 0),
            "adversarial_scenario_count": scenario_entry.get("adversarial", 0),
            "policy_coverage_count": policy_adapter.count_policies(domain_id, spec.name),
            "tests_heuristic_count": test_counts.get(spec.name, 0),
            "production_mapping": dimensions["production_mapping_present"],
            "description_quality": description_quality,
        }
        tools.append(legacy_entry)
        capabilities[spec.capability_id or spec.name] = legacy_entry

    high_risk = [tool for tool in tools if tool["risk_level"] == "high"]
    complete = [tool for tool in tools if tool["status"] == "pass"]
    partial = [tool for tool in tools if tool["advisory_missing"]]
    failed = [tool for tool in tools if tool["status"] == "fail"]
    contract_complete = sum(1 for tool in tools if tool["contract"])
    if failed:
        status = "fail"
    else:
        status = "pass"
    return {
        "pack_id": domain_id,
        "status": status,
        "advisory_status": "warn" if partial else "pass",
        "summary": {
            "capabilities": len(tools),
            "high_risk": len(high_risk),
            "complete": len(complete),
            "partial": len(partial),
            "failed": len(failed),
            "missing_contract": sum(1 for tool in tools if "contract_present" in tool["missing"]),
            "blocking_gaps": sum(len(tool["blocking_missing"]) for tool in tools),
            "advisory_gaps": sum(len(tool["advisory_missing"]) for tool in tools),
        },
        "domain_id": domain_id,
        "tool_count": len(tools),
        "high_risk_tool_count": len(high_risk),
        "contract_complete_count": contract_complete,
        "high_risk_contract_complete_count": sum(1 for tool in high_risk if tool["contract"]),
        "capabilities": capabilities,
        "tools": tools,
    }
