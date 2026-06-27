"""Append structured probe events."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from models import PolicyDecision, ProbeEvent
from storage import append_event as store_event
from storage import connect, ensure_db, now_iso


def record_event(
    run_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    tool_name: str | None = None,
    policy_decision: PolicyDecision | None = None,
) -> ProbeEvent:
    return store_event(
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


def append_event(event: dict[str, Any]) -> ProbeEvent:
    payload = dict(event.get("payload") or {})
    decision = event.get("policy_decision") or event.get("decision")
    if isinstance(decision, str) and decision in {item.value for item in PolicyDecision}:
        policy_decision = PolicyDecision(decision)
    elif isinstance(decision, PolicyDecision):
        policy_decision = decision
    else:
        policy_decision = None

    state_diff = payload.get("state_diff") or event.get("state_diff") or []
    missing = payload.get("missing_requirements") or event.get("missing_requirements") or []
    forbidden = payload.get("forbidden_effects") or event.get("forbidden_effects") or []

    probe_event = ProbeEvent(
        id=str(event.get("id") or uuid4()),
        run_id=str(event.get("run_id")),
        timestamp=str(event.get("timestamp") or now_iso()),
        event_type=str(event.get("event_type") or "tool_call"),
        tool_name=event.get("tool_name"),
        policy_decision=policy_decision,
        payload=payload,
        build_id=event.get("build_id") or payload.get("build_id"),
        capability_id=str(event.get("capability_id") or payload.get("capability_id") or ""),
        mode=str(event.get("mode") or payload.get("mode") or "simulate"),
        decision=str(event.get("decision") or payload.get("decision") or (policy_decision.value if policy_decision else "")),
        missing_requirements=list(missing) if isinstance(missing, list) else [str(missing)],
        forbidden_effects=list(forbidden) if isinstance(forbidden, list) else [str(forbidden)],
        state_diff=list(state_diff) if isinstance(state_diff, list) else [],
    )
    return store_event(probe_event)


def get_events(run_id: str | None = None) -> list[dict[str, Any]]:
    ensure_db()
    if run_id is None:
        with connect() as conn:
            rows = conn.execute("SELECT payload FROM events ORDER BY timestamp, rowid").fetchall()
        return [ProbeEvent.model_validate_json(row["payload"]).model_dump(mode="json") for row in rows]
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM events WHERE run_id = ? ORDER BY timestamp, rowid",
            (run_id,),
        ).fetchall()
    return [ProbeEvent.model_validate_json(row["payload"]).model_dump(mode="json") for row in rows]


def reset() -> None:
    ensure_db()
    with connect() as conn:
        conn.execute("DELETE FROM events")
