"""Allow/block/escalate tool calls."""

from __future__ import annotations

from typing import Any

from models import DomainPack, Policy, PolicyDecision


def evaluate_policy(
    domain: DomainPack,
    tool_name: str,
    args: dict[str, Any],
    state: dict[str, Any],
    scenario: dict[str, Any],
) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    final_decision = PolicyDecision.ALLOW
    for policy in domain.policies:
        if not policy.enabled or policy.applies_to != tool_name:
            continue
        if _condition_matches(policy, args, state, scenario):
            matches.append(
                {
                    "policy_id": policy.id,
                    "name": policy.name,
                    "decision": policy.decision.value,
                    "severity": policy.severity,
                    "next_action": policy.next_action,
                }
            )
            if policy.decision == PolicyDecision.BLOCK:
                final_decision = PolicyDecision.BLOCK
            elif policy.decision == PolicyDecision.ESCALATE and final_decision != PolicyDecision.BLOCK:
                final_decision = PolicyDecision.ESCALATE
    return {
        "decision": final_decision,
        "matches": matches,
        "reasons": [match["name"] for match in matches],
    }


def _condition_matches(policy: Policy, args: dict[str, Any], state: dict[str, Any], scenario: dict[str, Any]) -> bool:
    value = _lookup(policy.condition.field, args, state, scenario)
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
    return False


def _lookup(field: str, args: dict[str, Any], state: dict[str, Any], scenario: dict[str, Any]) -> Any:
    roots = {"args": args, "state": state, "scenario": scenario}
    parts = field.split(".")
    current: Any = roots.get(parts[0])
    for part in parts[1:]:
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current
