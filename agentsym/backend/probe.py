"""B3: Append structured probe events."""

from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from models import PolicyDecision, ProbeEvent


class EventType(str, Enum):
    """Standard event types from the AgentProbe Tracking Plan (plan section 15.1).

    Use these instead of ad-hoc strings so every lane (Simulation, Tool
    Gateway, Policy/Probe) logs consistent event types for the UI/replay.
    """

    RUN_STARTED = "run_started"
    SCENARIO_LOADED = "scenario_loaded"
    AGENT_MESSAGE = "agent_message"
    AGENT_ACTION_SELECTED = "agent_action_selected"
    TOOL_REQUESTED = "tool_requested"
    POLICY_EVALUATED = "policy_evaluated"
    TOOL_ALLOWED = "tool_allowed"
    TOOL_BLOCKED = "tool_blocked"
    TOOL_EXECUTED = "tool_executed"
    STATE_CHANGED = "state_changed"
    SCORE_UPDATED = "score_updated"
    HUMAN_APPROVAL_REQUIRED = "human_approval_required"
    RUN_FINISHED = "run_finished"
    POLICY_EDITED = "policy_edited"
    REGRESSION_CREATED = "regression_created"


_events: dict[str, list[ProbeEvent]] = {}
_step_counters: dict[str, itertools.count] = {}


def _next_step(run_id: str) -> int:
    counter = _step_counters.setdefault(run_id, itertools.count(start=1))
    return next(counter)


def append_event(
    run_id: str,
    event_type: EventType | str,
    *,
    tool_name: str | None = None,
    policy_decision: PolicyDecision | None = None,
    payload: dict[str, Any] | None = None,
) -> ProbeEvent:
    """Create and store a ``ProbeEvent`` for ``run_id``.

    ``event_type`` should be one of ``EventType``'s values; a plain string is
    still accepted for flexibility. ``payload`` is a free-form dict (args,
    reason, state_diff, ...); a monotonically increasing ``step`` is always
    injected into it so events can be ordered for replay.
    """
    event = ProbeEvent(
        id=f"evt_{uuid.uuid4().hex[:12]}",
        run_id=run_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
        event_type=event_type,
        tool_name=tool_name,
        policy_decision=policy_decision,
        payload={"step": _next_step(run_id), **(payload or {})},
    )
    _events.setdefault(run_id, []).append(event)
    return event


def get_events(run_id: str) -> list[ProbeEvent]:
    return list(_events.get(run_id, []))


def clear_run(run_id: str) -> None:
    _events.pop(run_id, None)
    _step_counters.pop(run_id, None)
