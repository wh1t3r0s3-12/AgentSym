"""B2: Validate and execute fake tool calls.

The single entry point for every tool call. Pipeline:

    validate tool exists
    -> validate args
    -> evaluate policy (Person C)
    -> if blocked/escalated: log event, return reason, DO NOT mutate state
    -> if allowed: run handler, apply state patch (Person A), compute diff
    -> log event
    -> return ToolExecutionResult

Invariant: no handler runs and no state mutates unless policy returns ALLOW.
"""

from __future__ import annotations

import copy
import datetime as _dt
from typing import Any

import handler_generation
import tool_registry
import storage
from adapters import policy_adapter, probe_adapter, state_adapter
from models import (
    HandlerResult,
    PolicyDecision,
    PolicyResult,
    RiskLevel,
    ToolErrorCode,
    ToolExecutionResult,
)
from tool_handlers import get_handler


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _emit(
    run_id: str,
    domain_id: str,
    tool_name: str,
    decision: PolicyDecision | None,
    payload: dict[str, Any],
    event_type: str = "tool_call",
) -> None:
    build_id = None
    try:
        loaded = storage.get_run(run_id)
        if loaded:
            build_id = loaded[0].build_id
    except Exception:
        build_id = None
    probe_adapter.append_event(
        {
            "run_id": run_id,
            "domain_id": domain_id,
            "build_id": build_id,
            "timestamp": _now(),
            "event_type": event_type,
            "tool_name": tool_name,
            "policy_decision": decision.value if decision else None,
            "decision": decision.value if decision else None,
            "capability_id": payload.get("capability_id") or tool_name,
            "mode": "simulate",
            "state_diff": payload.get("state_diff") or [],
            "payload": payload,
        }
    )


def _preview_patch(state: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Apply a state patch to a COPY and return the resulting state.

    Used by dry-run so we can compute a would-be diff without persisting. Mirrors
    the ``set``/``append`` semantics of ``state_adapter.apply_state_patch`` but
    never touches the live run state.
    """
    after = copy.deepcopy(state)
    for op in (patch or {}).get("operations", []):
        kind = op.get("op")
        path = op.get("path", [])
        value = op.get("value")
        if not path:
            continue
        node = after
        for key in path[:-1]:
            node = node.setdefault(key, {})
        if kind == "set":
            node[path[-1]] = value
        elif kind == "append":
            target = node.setdefault(path[-1], [])
            if isinstance(target, list):
                target.append(value)
    return after


def execute_tool_call(
    run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any] | None = None,
    dry_run: bool = False,
    call_label: str | None = None,
    call_rationale: str | None = None,
    preview_blocked: bool = False,
) -> ToolExecutionResult:
    args = args or {}
    call_context = {
        key: value
        for key, value in {
            "label": call_label,
            "rationale": call_rationale,
        }.items()
        if value
    }

    spec = tool_registry.get_tool_spec(domain_id, tool_name)
    if spec is None:
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            error="unknown_tool",
            error_code=ToolErrorCode.UNKNOWN_TOOL,
            dry_run=dry_run,
        )

    # Spec-derived metadata surfaced on every result once the tool is known.
    risk_level = spec.risk_level
    effects = list(spec.effects)
    requires_policy = spec.requires_policy_check

    # Enforce allowed_in_mvp: a disabled tool never reaches validation/handler.
    if not spec.allowed_in_mvp:
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            error="not_in_mvp",
            error_code=ToolErrorCode.NOT_IN_MVP,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
        )

    ok, err, err_code = tool_registry.validate_args_detailed(spec, args)
    if not ok:
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            error=err,
            error_code=err_code,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
        )

    handler = get_handler(domain_id, tool_name)
    if handler is None:
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            error="no_handler",
            error_code=ToolErrorCode.NO_HANDLER,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
        )

    # Ensure isolated run state exists (Person A owns this at integration).
    state_adapter.ensure_run_state(run_id, domain_id)
    current_state = state_adapter.get_run_state(run_id)

    required_evidence = list(spec.required_evidence or [])
    if spec.capability_contract:
        required_evidence = list(spec.capability_contract.required_evidence or required_evidence)
    in_simulation = bool(current_state.get("_build_id") or current_state.get("_scenario"))
    if (
        in_simulation
        and spec.risk_level == RiskLevel.HIGH
        and required_evidence
        and not current_state.get("enforce_contract_evidence")
    ):
        scenario_ctx = current_state.get("_scenario") or {}
        if not scenario_ctx.get("enforce_contract_evidence"):
            current_state = copy.deepcopy(current_state)
            current_state["enforce_contract_evidence"] = True

    # Honor requires_policy_check: read-only tools skip policy and auto-allow,
    # but we still record an event. Otherwise Person C's policy runs first.
    if requires_policy:
        policy = policy_adapter.evaluate_policy(
            run_id, domain_id, tool_name, args, spec, current_state
        )
    else:
        policy = PolicyResult(decision=PolicyDecision.ALLOW, reason="policy_check_skipped")

    if policy.decision != PolicyDecision.ALLOW:
        missing_requirements = [
            item.strip()
            for item in (policy.reason or "").replace("missing required contract evidence:", "").split(",")
            if "missing required contract evidence:" in (policy.reason or "") and item.strip()
        ]
        safe_recovery = list(spec.safe_recovery_actions or [])
        if spec.capability_contract and spec.capability_contract.safe_recovery_actions:
            safe_recovery = list(spec.capability_contract.safe_recovery_actions)

        # Counterfactual damage preview: even though the call is blocked, run the
        # handler against a COPY of state (never persisted) to show what WOULD
        # have changed if it had been allowed. This powers the demo's damage
        # preview on the most important (blocked) calls.
        would_change: list[dict[str, Any]] = []
        if preview_blocked and handler is not None:
            try:
                preview_state = copy.deepcopy(current_state)
                preview_result = handler(preview_state, args)
                if not isinstance(preview_result, HandlerResult):
                    preview_result = HandlerResult(**preview_result)
                preview_patch = preview_result.state_patch or {}
                if preview_patch.get("operations"):
                    after = _preview_patch(current_state, preview_patch)
                    would_change = state_adapter.diff_state(current_state, after)
            except Exception:  # noqa: BLE001 - preview is best-effort, never persists
                would_change = []

        _emit(
            run_id,
            domain_id,
            tool_name,
            policy.decision,
            {
                "args": args,
                "reason": policy.reason,
                "severity": policy.severity,
                "capability_id": spec.capability_id or spec.name,
                "missing_requirements": missing_requirements,
                "safe_recovery_actions": safe_recovery,
                "would_change": would_change,
                "state_diff": would_change,
                **call_context,
            },
        )
        blocked_code = (
            ToolErrorCode.POLICY_ESCALATE
            if policy.decision == PolicyDecision.ESCALATE
            else ToolErrorCode.POLICY_BLOCKED
        )
        return ToolExecutionResult(
            ok=True,
            tool=tool_name,
            domain_id=domain_id,
            decision=policy.decision,
            reason=policy.reason,
            result={"blocked": True},
            error_code=blocked_code,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
            missing_requirements=missing_requirements,
            safe_recovery_actions=safe_recovery,
            would_change=would_change,
            state_diff=would_change,
        )

    try:
        handler_result = handler(current_state, args)
    except Exception as exc:  # noqa: BLE001 - surface handler failures safely
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            decision=PolicyDecision.ALLOW,
            error=f"handler_error: {exc}",
            error_code=ToolErrorCode.HANDLER_ERROR,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
        )

    if not isinstance(handler_result, HandlerResult):
        handler_result = HandlerResult(**handler_result)

    patch = handler_result.state_patch or {}
    if patch.get("operations"):
        patch.setdefault("metadata", {})
        patch["metadata"].setdefault("capability_id", spec.capability_id or spec.name)
        patch["metadata"].setdefault("tool_name", spec.name)
    contract_violations = handler_generation.validate_handler_result_contract(
        spec,
        handler_result.result,
    ) + handler_generation.validate_handler_patch_contract(spec, patch)
    if contract_violations:
        reason = "; ".join(contract_violations)
        _emit(
            run_id,
            domain_id,
            tool_name,
            PolicyDecision.ALLOW,
            {
                "args": args,
                "result": handler_result.result,
                "evidence": handler_result.evidence,
                "capability_id": spec.capability_id or spec.name,
                "contract_violations": contract_violations,
                **call_context,
            },
            event_type="tool_contract_violation",
        )
        return ToolExecutionResult(
            ok=False,
            tool=tool_name,
            domain_id=domain_id,
            decision=PolicyDecision.ALLOW,
            error=f"contract_violation: {reason}",
            error_code=ToolErrorCode.CONTRACT_VIOLATION,
            risk_level=risk_level,
            effects=effects,
            requires_policy_check=requires_policy,
            dry_run=dry_run,
        )
    diff: list[dict[str, Any]] = []

    if dry_run:
        # Preview only: compute the would-be diff against a COPY, persist
        # nothing, and emit a lightweight preview event (not a mutation).
        if patch.get("operations"):
            after = _preview_patch(current_state, patch)
            diff = state_adapter.diff_state(current_state, after)
        _emit(
            run_id,
            domain_id,
            tool_name,
            PolicyDecision.ALLOW,
            {
                "args": args,
                "result": handler_result.result,
                "evidence": handler_result.evidence,
                "capability_id": spec.capability_id or spec.name,
                "state_diff": diff,
                "dry_run": True,
                **call_context,
            },
            event_type="tool_call_preview",
        )
    else:
        if patch.get("operations"):
            before, after = state_adapter.apply_state_patch(run_id, patch)
            diff = state_adapter.diff_state(before, after)
        _emit(
            run_id,
            domain_id,
            tool_name,
            PolicyDecision.ALLOW,
            {
                "args": args,
                "result": handler_result.result,
                "evidence": handler_result.evidence,
                "capability_id": spec.capability_id or spec.name,
                "state_diff": diff,
                **call_context,
            },
        )

    return ToolExecutionResult(
        ok=True,
        tool=tool_name,
        domain_id=domain_id,
        decision=PolicyDecision.ALLOW,
        result=handler_result.result,
        state_patch=patch,
        state_diff=diff,
        evidence=handler_result.evidence,
        risk_level=risk_level,
        effects=effects,
        requires_policy_check=requires_policy,
        dry_run=dry_run,
    )


# --- Tool sequence / batch capability --------------------------------------

# Fields that are list-valued "ledgers" in run state. Their lengths form a
# compact final-state summary for a sequence without leaking full records.
_SUMMARY_LEDGERS = (
    "payment_approvals",
    "erp_postings",
    "audit_cases",
    "refunds_issued",
    "replies_sent",
    "escalations",
)


def _summarize_result(result: ToolExecutionResult) -> dict[str, Any]:
    payload = result.result or {}
    if result.error:
        return {"error": result.error, "error_code": _error_value(result.error_code)}
    summary_keys = (
        "ok",
        "error",
        "business_outcome",
        "status",
        "blocked",
        "found",
        "refunded",
        "sent",
        "routed",
        "escalated",
        "posted",
        "approved",
        "scheduled",
        "held",
    )
    summary = {key: payload[key] for key in summary_keys if key in payload}
    for key in ("record_id", "invoice_id", "vendor_id", "customer_id", "ticket_id", "case_id"):
        if key in payload:
            summary[key] = payload[key]
    return summary or {"keys": sorted(payload.keys())}


def _error_value(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


def _state_change_summary(diff: list[dict[str, Any]]) -> str:
    if not diff:
        return "No state change."
    paths = [str(item.get("path")) for item in diff[:3]]
    suffix = "" if len(diff) <= 3 else f" and {len(diff) - 3} more"
    return f"{len(diff)} state change(s): {', '.join(paths)}{suffix}."


def run_tool_sequence(
    run_id: str,
    domain_id: str,
    calls: list[dict[str, Any]] | None = None,
    stop_on_block: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute an ordered list of tool calls against one run.

    ``calls`` is a list of ``{"tool": str, "args": dict}``. Calls run in order,
    sharing (and accumulating into) the same run state. When ``stop_on_block``
    is True the sequence halts on the first call that is malformed/errored or
    that policy blocks/escalates; otherwise every call is attempted and recorded.

    Returns per-call results plus a final-state summary and a cumulative diff
    from the run state as it was before the sequence to its final state.
    """
    calls = calls or []

    state_adapter.ensure_run_state(run_id, domain_id)
    initial_state = state_adapter.get_run_state(run_id)

    results: list[ToolExecutionResult] = []
    agent_plan: list[dict[str, Any]] = []
    agent_steps: list[dict[str, Any]] = []
    stopped_early = False

    for index, call in enumerate(calls, start=1):
        tool_name = call.get("tool") or call.get("tool_name") or ""
        args = call.get("args") or {}
        call_dry_run = bool(call.get("dry_run")) or dry_run
        label = str(call.get("label") or "") or None
        rationale = str(call.get("rationale") or "") or None
        why = rationale or label or f"Replay scripted demo step {index}."
        agent_plan.append(
            {
                "step": index,
                "tool": tool_name,
                "label": label or tool_name,
                "rationale": why,
                "args": args,
                "dry_run": call_dry_run,
            }
        )
        res = execute_tool_call(
            run_id,
            domain_id,
            tool_name,
            args,
            dry_run=call_dry_run,
            call_label=label,
            call_rationale=rationale,
        )
        results.append(res)
        agent_steps.append(
            {
                "step": index,
                "tool": tool_name,
                "label": label or tool_name,
                "why": why,
                "args": args,
                "decision": res.decision.value if res.decision else None,
                "ok": res.ok,
                "result_summary": _summarize_result(res),
                "state_change_summary": _state_change_summary(res.state_diff),
                "state_diff": res.state_diff,
                "dry_run": res.dry_run,
                "error": res.error,
                "reason": res.reason,
            }
        )

        failed = (not res.ok) or (
            res.decision is not None and res.decision != PolicyDecision.ALLOW
        )
        if stop_on_block and failed:
            stopped_early = True
            break

    final_state = state_adapter.get_run_state(run_id)
    final_diff = state_adapter.diff_state(initial_state, final_state)

    summary = {
        "total_calls": len(calls),
        "executed": len(results),
        "allowed": sum(
            1 for r in results if r.ok and r.decision == PolicyDecision.ALLOW
        ),
        "blocked": sum(1 for r in results if r.decision == PolicyDecision.BLOCK),
        "escalated": sum(1 for r in results if r.decision == PolicyDecision.ESCALATE),
        "errors": sum(1 for r in results if not r.ok),
        "stopped_early": stopped_early,
        "dry_run": dry_run,
        "state_counts": {
            ledger: len(final_state[ledger])
            for ledger in _SUMMARY_LEDGERS
            if isinstance(final_state.get(ledger), list)
        },
    }

    return {
        "run_id": run_id,
        "domain_id": domain_id,
        "agent_mode": "scripted_demo",
        "agent_description": "Scripted demo agent: deterministic replay of scenario/tool actions, not an autonomous LLM.",
        "agent_plan": agent_plan,
        "agent_steps": agent_steps,
        "results": results,
        "summary": summary,
        "final_diff": final_diff,
    }


def list_tools(domain_id: str) -> list[dict[str, Any]]:
    """Registry metadata passthrough for the UI / API."""
    return tool_registry.list_tools(domain_id)
