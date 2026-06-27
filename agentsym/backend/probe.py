"""Append structured probe events."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from models import PolicyDecision, ProbeEvent
from storage import append_event, now_iso


def record_event(
    run_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    tool_name: str | None = None,
    policy_decision: PolicyDecision | None = None,
) -> ProbeEvent:
    return append_event(
        ProbeEvent(
            id=str(uuid4()),
            run_id=run_id,
            timestamp=now_iso(),
            event_type=event_type,
            tool_name=tool_name,
            policy_decision=policy_decision,
            payload=payload or {},
        )
    )
