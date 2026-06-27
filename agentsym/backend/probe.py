"""B3: Append structured probe events."""

from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timezone
from typing import Any

from models import PolicyDecision, ProbeEvent

_events: dict[str, list[ProbeEvent]] = {}
_step_counters: dict[str, itertools.count] = {}


def _next_step(run_id: str) -> int:
    counter = _step_counters.setdefault(run_id, itertools.count(start=1))
    return next(counter)


def append_event(
    run_id: str,
    event_type: str,
    *,
    tool_name: str | None = None,
    policy_decision: PolicyDecision | None = None,
    payload: dict[str, Any] | None = None,
) -> ProbeEvent:
    """Create and store a ``ProbeEvent`` for ``run_id``.

    ``payload`` is a free-form dict (args, reason, state_diff, ...); a
    monotonically increasing ``step`` is always injected into it so events
    can be ordered for replay.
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
