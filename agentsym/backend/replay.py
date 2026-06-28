"""Convert probe events into replay timeline steps."""

from __future__ import annotations

from typing import Any

from models import ProbeEvent


def _decision_value(value: Any) -> str | None:
    if hasattr(value, "value"):
        return value.value
    return str(value) if value is not None else None


def _summarize_result(payload: dict[str, Any]) -> dict[str, Any]:
    result = payload.get("result") or {}
    if not isinstance(result, dict):
        return {"value": result}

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
    summary = {key: result[key] for key in summary_keys if key in result}
    for key in ("record_id", "invoice_id", "vendor_id", "customer_id", "ticket_id", "case_id"):
        if key in result:
            summary[key] = result[key]
    return summary or {"keys": sorted(result.keys())}


def _state_change_summary(diff: list[dict[str, Any]]) -> str:
    if not diff:
        return "No state change."
    paths = [str(item.get("path")) for item in diff[:3]]
    suffix = "" if len(diff) <= 3 else f" and {len(diff) - 3} more"
    return f"{len(diff)} state change(s): {', '.join(paths)}{suffix}."


def build_timeline(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(events or [], key=lambda event: event.get("timestamp") or "")
    timeline: list[dict[str, Any]] = []
    for index, event in enumerate(ordered, start=1):
        payload = event.get("payload") or {}
        state_diff = payload.get("state_diff") or []
        timeline.append(
            {
                "index": index,
                "timestamp": event.get("timestamp"),
                "event_type": event.get("event_type"),
                "tool": event.get("tool_name"),
                "decision": _decision_value(event.get("policy_decision")),
                "reason": payload.get("reason") or payload.get("error"),
                "label": payload.get("label"),
                "rationale": payload.get("rationale"),
                "why": payload.get("rationale") or payload.get("label"),
                "args": payload.get("args") or {},
                "result_summary": _summarize_result(payload),
                "state_change_summary": _state_change_summary(state_diff),
                "state_diff": state_diff,
                "dry_run": bool(payload.get("dry_run", False)),
            }
        )
    return timeline


def build_replay(events: list[ProbeEvent]) -> dict[str, Any]:
    return {
        "events": [event.model_dump(mode="json") for event in events],
        "summary": [
            {
                "timestamp": event.timestamp,
                "type": event.event_type,
                "tool": event.tool_name,
                "decision": event.policy_decision.value if event.policy_decision else None,
                "label": _label(event),
                # Carry the attempted args so the UI can replay the real call in
                # a counterfactual (instead of hardcoded demo args).
                "args": (event.payload or {}).get("args") or {},
            }
            for event in events
        ],
    }


def _label(event: ProbeEvent) -> str:
    if event.event_type == "tool_blocked":
        return f"{event.tool_name} blocked"
    if event.event_type == "tool_executed":
        return f"{event.tool_name} executed"
    if event.event_type == "policy_evaluated":
        reason = event.payload.get("reason")
        reasons = event.payload.get("reasons") or []
        if reason:
            return f"Policy checked: {reason}"
        return "Policy checked" if not reasons else f"Policy checked: {', '.join(reasons)}"
    return event.event_type.replace("_", " ")
