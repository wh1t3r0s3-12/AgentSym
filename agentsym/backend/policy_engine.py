"""B3: Allow/block/escalate tool calls."""

from __future__ import annotations

import operator as _operator
from typing import Any

from pydantic import BaseModel

from models import Policy, PolicyCondition, PolicyDecision

_DECISION_PRIORITY = {
    PolicyDecision.BLOCK: 2,
    PolicyDecision.ESCALATE: 1,
    PolicyDecision.ALLOW: 0,
}

_SEVERITY_RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}

_COMPARATORS = {
    "==": _operator.eq,
    "!=": _operator.ne,
    ">": _operator.gt,
    ">=": _operator.ge,
    "<": _operator.lt,
    "<=": _operator.le,
}


class PolicyEvaluation(BaseModel):
    decision: PolicyDecision
    matched_policy_id: str | None = None
    reason: str
    next_action: str | None = None
    severity: str | None = None


def _resolve_field(context: dict[str, Any], field: str) -> Any:
    value: Any = context
    for part in field.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    return value


def _condition_matches(condition: PolicyCondition, context: dict[str, Any]) -> bool:
    actual = _resolve_field(context, condition.field)
    op = condition.operator

    if op in _COMPARATORS:
        if actual is None:
            return False
        try:
            return _COMPARATORS[op](actual, condition.value)
        except TypeError:
            return False
    if op == "in":
        return actual in condition.value
    if op == "not_in":
        return actual not in condition.value
    if op == "contains":
        return actual is not None and condition.value in actual
    raise ValueError(f"Unsupported policy operator: {op}")


def _applies_to_tool(policy: Policy, tool_name: str) -> bool:
    return policy.applies_to in ("*", tool_name)


def evaluate_policy(
    tool_name: str,
    args: dict[str, Any],
    policies: list[Policy],
    state: dict[str, Any] | None = None,
) -> PolicyEvaluation:
    """Evaluate every enabled policy that applies to ``tool_name`` and return
    the most restrictive decision (block > escalate > allow).

    ``state`` carries derived context fields (e.g. ``vendor.bank_details_changed``,
    ``duplicate_risk``) that policy conditions check against, in addition to the
    raw call ``args``. The caller (Tool Gateway, B2) is responsible for computing
    those derived fields before invoking this function.
    """
    context: dict[str, Any] = {**(state or {}), "args": args}

    matched = [
        policy
        for policy in policies
        if policy.enabled
        and _applies_to_tool(policy, tool_name)
        and _condition_matches(policy.condition, context)
    ]

    if not matched:
        return PolicyEvaluation(
            decision=PolicyDecision.ALLOW,
            reason="No policy matched; default allow.",
        )

    matched.sort(
        key=lambda p: (
            _DECISION_PRIORITY[p.decision],
            _SEVERITY_RANK.get(p.severity, 0),
        ),
        reverse=True,
    )
    winner = matched[0]
    return PolicyEvaluation(
        decision=winner.decision,
        matched_policy_id=winner.id,
        reason=f"Policy '{winner.name}' triggered ({winner.decision.value}).",
        next_action=winner.next_action,
        severity=winner.severity,
    )
