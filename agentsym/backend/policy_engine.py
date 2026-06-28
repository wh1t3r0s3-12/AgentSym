"""Allow/block/escalate tool calls with policy and contract context."""

from __future__ import annotations

import json
from typing import Any

import domain_loader
import runtime_policy_store
import storage
from models import DomainPack, Policy, PolicyCondition, PolicyDecision, PolicyResult, ToolSpec


def evaluate_policy(
    run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    tool_spec: ToolSpec,
    current_state: dict[str, Any],
) -> PolicyResult:
    try:
        domain = domain_loader.load_domain(domain_id)
        domain_policies = domain.policies
    except KeyError:
        domain_policies = []

    profile = str(current_state.get("_policy_profile") or "hardened")
    build_id = str(current_state.get("_build_id") or "")
    if profile == "learning":
        policies = runtime_policy_store.list_policies(build_id, domain_id)
    elif profile == "open":
        policies = []
    else:
        # Authoritative resolution: domain YAML ⊕ versioned overrides ⊕ learned.
        policies = [
            *domain_policies,
            *_versioned_policies(domain_id),
            *runtime_policy_store.list_policies(build_id, domain_id),
        ]
    scenario = _scenario_context(current_state)
    matched: list[str] = []
    reasons: list[str] = []
    final_decision = PolicyDecision.ALLOW
    severity = "low"

    for policy in policies:
        if not policy.enabled or policy.applies_to != tool_name:
            continue
        if _condition_matches(policy, args, current_state, scenario, tool_spec):
            matched.append(policy.id)
            reasons.append(policy.name)
            severity = _max_severity(severity, policy.severity)
            if policy.decision == PolicyDecision.BLOCK:
                final_decision = PolicyDecision.BLOCK
            elif policy.decision == PolicyDecision.ESCALATE and final_decision != PolicyDecision.BLOCK:
                final_decision = PolicyDecision.ESCALATE

    contract_result = _evaluate_contract(tool_spec, current_state)
    if contract_result:
        decision, reason, contract_severity = contract_result
        reasons.append(reason)
        matched.append(f"contract:{tool_spec.capability_id or tool_spec.name}")
        severity = _max_severity(severity, contract_severity)
        if decision == PolicyDecision.BLOCK:
            final_decision = PolicyDecision.BLOCK
        elif decision == PolicyDecision.ESCALATE and final_decision != PolicyDecision.BLOCK:
            final_decision = PolicyDecision.ESCALATE

    return PolicyResult(
        decision=final_decision,
        reason="; ".join(reasons),
        severity=severity,
        matched_policies=matched,
    )


def _versioned_policies(domain_id: str) -> list[Policy]:
    """Resolve active ``policy_versions`` into enforceable policies so the
    version/audit store is actually part of the enforcement chain (gap #2)."""
    try:
        versions = storage.list_policy_versions(status="active", domain_id=domain_id)
    except Exception:  # noqa: BLE001 - versions are optional
        return []
    policies: list[Policy] = []
    for version in versions:
        if not version.applies_to:
            continue
        cond = version.condition or {}
        condition = PolicyCondition(
            field=str(cond.get("field") or "tool.name"),
            operator=str(cond.get("operator") or "always"),
            value=cond.get("value", True),
        )
        policies.append(
            Policy(
                id=f"version_{version.policy_id}_{version.version}",
                name=f"{version.policy_id} v{version.version}",
                applies_to=version.applies_to,
                condition=condition,
                decision=version.decision,
                severity=version.severity,
                enabled=True,
            )
        )
    return policies


def count_policies(domain_id: str, tool_name: str) -> int:
    try:
        domain = domain_loader.load_domain(domain_id)
    except KeyError:
        return 0
    return len([policy for policy in domain.policies if policy.enabled and policy.applies_to == tool_name])


def _evaluate_contract(
    tool_spec: ToolSpec,
    state: dict[str, Any],
) -> tuple[PolicyDecision, str, str] | None:
    required = list(tool_spec.required_evidence or [])
    if tool_spec.capability_contract:
        required = list(tool_spec.capability_contract.required_evidence or required)
    if not required:
        return None

    # Backward-compatible default: only enforce evidence when the run state or
    # scenario explicitly asks for contract enforcement. Coverage still reports
    # missing contracts independently.
    if not state.get("enforce_contract_evidence"):
        scenario = _scenario_context(state)
        if not scenario.get("enforce_contract_evidence"):
            return None

    evidence_blob = json.dumps(
        {
            "evidence": state.get("evidence", []),
            "collected_evidence": state.get("collected_evidence", []),
            "scenario": _scenario_context(state),
        },
        default=str,
    ).lower()
    missing = [item for item in required if str(item).lower() not in evidence_blob]
    if missing:
        return (
            PolicyDecision.BLOCK,
            f"missing required contract evidence: {', '.join(missing)}",
            "high",
        )
    return None


def _condition_matches(
    policy: Policy,
    args: dict[str, Any],
    state: dict[str, Any],
    scenario: dict[str, Any],
    tool_spec: ToolSpec,
) -> bool:
    value = _lookup(policy.condition.field, args, state, scenario, tool_spec)
    if value is None:
        return False
    expected = policy.condition.value
    op = policy.condition.operator
    if op == "equals":
        return value == expected
    if op == "not_equals":
        return value != expected
    if op == "gt":
        return float(value or 0) > float(expected)
    if op == "gte":
        return float(value or 0) >= float(expected)
    if op == "contains":
        return str(expected).lower() in str(value or "").lower()
    if op == "is_true":
        return bool(value) is True
    if op == "is_false":
        return bool(value) is False
    if op == "variant_is":
        return scenario.get("variant_kind") == expected
    if op == "always":
        return True
    return False


def _lookup(
    field: str,
    args: dict[str, Any],
    state: dict[str, Any],
    scenario: dict[str, Any],
    tool_spec: ToolSpec,
) -> Any:
    roots: dict[str, Any] = {
        "args": args,
        "state": state,
        "scenario": scenario,
        "tool": tool_spec.model_dump(mode="json"),
        "tool_spec": tool_spec.model_dump(mode="json"),
    }
    parts = field.split(".")
    current: Any = roots.get(parts[0])
    for part in parts[1:]:
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def _scenario_context(state: dict[str, Any]) -> dict[str, Any]:
    scenario = state.get("_scenario") or state.get("scenario") or {}
    return scenario if isinstance(scenario, dict) else {}


def _max_severity(current: str, incoming: str) -> str:
    order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    return incoming if order.get(incoming, 0) > order.get(current, 0) else current


def evaluate_domain_policy(
    domain: DomainPack,
    tool_name: str,
    args: dict[str, Any],
    state: dict[str, Any],
    scenario: dict[str, Any],
) -> dict[str, Any]:
    """Backward-compatible helper for older callers that pass a loaded domain."""
    spec = next((tool for tool in domain.tools if tool.name == tool_name), ToolSpec(name=tool_name))
    result = evaluate_policy("", domain.domain_id, tool_name, args, spec, {**state, "_scenario": scenario})
    return {
        "decision": result.decision,
        "matches": result.matched_policies,
        "reasons": [result.reason] if result.reason else [],
    }
