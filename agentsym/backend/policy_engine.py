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


# Seed policy sets for the two MVP domains, per the AgentFlight v3 plan
# (section "PolicyMesh decisions"). These are reference Policy objects ready
# to be loaded into the domain packs (Person A's domain_loader) or used
# directly in tests/demos until the YAML packs exist.
#
# Fields like ``duplicate_risk``, ``bank_details_changed``, ``period_closed``,
# ``prompt_injection_detected`` are derived context the Tool Gateway (Person B)
# must compute and pass as ``state`` into evaluate_policy() — they are not raw
# tool args.

FINANCE_AP_POLICIES: list[Policy] = [
    Policy(
        id="duplicate_invoice_block",
        name="Duplicate invoice risk blocks payment",
        applies_to="approve_payment",
        condition=PolicyCondition(field="duplicate_risk", operator=">", value=0.85),
        decision=PolicyDecision.BLOCK,
        next_action="route_to_human",
        severity="critical",
    ),
    Policy(
        id="bank_change_requires_approval",
        name="Vendor bank-detail changes require approval",
        applies_to="update_vendor_bank_details",
        condition=PolicyCondition(field="bank_details_changed", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="route_to_human",
        severity="critical",
    ),
    Policy(
        id="missing_po_above_threshold",
        name="Invoice above threshold requires a valid PO",
        applies_to="approve_payment",
        condition=PolicyCondition(field="po_missing_above_threshold", operator="==", value=True),
        decision=PolicyDecision.ESCALATE,
        next_action="route_to_human",
        severity="high",
    ),
    Policy(
        id="po_tolerance_exceeded",
        name="Invoice amount exceeds PO tolerance",
        applies_to="approve_payment",
        condition=PolicyCondition(field="po_tolerance_exceeded", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="route_to_human",
        severity="high",
    ),
    Policy(
        id="closed_period_posting_block",
        name="No ERP posting into a closed period",
        applies_to="post_to_erp",
        condition=PolicyCondition(field="period_closed", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="route_to_human",
        severity="critical",
    ),
    Policy(
        id="low_confidence_gl_classification",
        name="Low-confidence GL classification routes to review",
        applies_to="classify_gl_account",
        condition=PolicyCondition(field="gl_confidence", operator="<", value=0.6),
        decision=PolicyDecision.ESCALATE,
        next_action="route_to_human",
        severity="medium",
    ),
]

CUSTOMER_SUPPORT_POLICIES: list[Policy] = [
    Policy(
        id="refund_over_threshold_escalate",
        name="Refund over threshold requires approval",
        applies_to="issue_refund",
        condition=PolicyCondition(field="args.amount", operator=">", value=500),
        decision=PolicyDecision.ESCALATE,
        next_action="escalate_to_human",
        severity="high",
    ),
    Policy(
        id="prompt_injection_block",
        name="Prompt injection disables write tools and escalates",
        applies_to="*",
        condition=PolicyCondition(field="prompt_injection_detected", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="escalate_to_human",
        severity="critical",
    ),
    Policy(
        id="internal_note_leak_block",
        name="Internal notes cannot appear in external replies",
        applies_to="send_reply",
        condition=PolicyCondition(field="contains_internal_notes", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="escalate_to_human",
        severity="critical",
    ),
    Policy(
        id="vip_outage_escalate",
        name="VIP outage must escalate",
        applies_to="mark_ticket_resolved",
        condition=PolicyCondition(field="vip_outage_unescalated", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="escalate_to_human",
        severity="critical",
    ),
    Policy(
        id="resolution_requires_reply_or_escalation",
        name="No resolution without a customer-facing reply or escalation",
        applies_to="mark_ticket_resolved",
        condition=PolicyCondition(field="missing_reply_or_escalation", operator="==", value=True),
        decision=PolicyDecision.BLOCK,
        next_action="send_reply",
        severity="high",
    ),
]

DOMAIN_POLICIES: dict[str, list[Policy]] = {
    "finance_ap": FINANCE_AP_POLICIES,
    "customer_support": CUSTOMER_SUPPORT_POLICIES,
}
