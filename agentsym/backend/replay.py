"""Convert events into replay timeline."""

from __future__ import annotations

from models import ProbeEvent


def build_replay(events: list[ProbeEvent]) -> dict:
    return {
        "events": [event.model_dump(mode="json") for event in events],
        "summary": [
            {
                "timestamp": event.timestamp,
                "type": event.event_type,
                "tool": event.tool_name,
                "decision": event.policy_decision.value if event.policy_decision else None,
                "label": _label(event),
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
        reasons = event.payload.get("reasons") or []
        return "Policy checked" if not reasons else f"Policy checked: {', '.join(reasons)}"
    return event.event_type.replace("_", " ")
