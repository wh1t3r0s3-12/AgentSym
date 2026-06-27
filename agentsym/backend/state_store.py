from __future__ import annotations

import copy
import hashlib
import json
from typing import Any
from uuid import uuid4

from adapters._fake_seed import get_fake_seed
from models import StateDiffRecord, StateSnapshot
from storage import (
    connect,
    insert_state_diff,
    insert_state_snapshot,
    get_run_state_record,
    list_state_diffs,
    list_state_snapshots,
    now_iso,
    upsert_run_state,
)

_MISSING = object()


def ensure_run_state(run_id: str, domain_id: str) -> None:
    if get_run_state_record(run_id) is not None:
        return
    state = copy.deepcopy(get_fake_seed(domain_id))
    upsert_run_state(run_id, domain_id, state)
    record_state_snapshot(run_id, state, label="state_initialized")


def set_run_state(run_id: str, state: dict[str, Any]) -> None:
    existing = get_run_state_record(run_id)
    domain_id = existing[0] if existing else str(state.get("domain_id") or "unknown")
    upsert_run_state(run_id, domain_id, copy.deepcopy(state))
    record_state_snapshot(run_id, state, label="state_set")


def get_run_state(run_id: str) -> dict[str, Any]:
    record = get_run_state_record(run_id)
    if record is None:
        return {}
    return copy.deepcopy(record[1])


def apply_state_patch(run_id: str, patch: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    record = get_run_state_record(run_id)
    domain_id = record[0] if record else "unknown"
    before = copy.deepcopy(record[1] if record else {})
    after = copy.deepcopy(before)
    for op in (patch or {}).get("operations", []):
        _apply_operation(after, op)
    upsert_run_state(run_id, domain_id, after)
    diff = diff_state(before, after)
    step = _next_step(run_id)
    record_state_snapshot(run_id, before, step=step, label="before_patch")
    record_state_snapshot(run_id, after, step=step, label="after_patch")
    if diff:
        metadata = patch.get("metadata") or {}
        insert_state_diff(
            StateDiffRecord(
                id=str(uuid4()),
                run_id=run_id,
                step=step,
                capability_id=str(metadata.get("capability_id") or ""),
                tool_name=str(metadata.get("tool_name") or ""),
                diff=diff,
                created_at=now_iso(),
            )
        )
    return before, copy.deepcopy(after)


def diff_state(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    _diff(before, after, "", changes)
    return changes


def record_state_snapshot(
    run_id: str,
    state: dict[str, Any],
    *,
    step: int | None = None,
    label: str = "",
) -> StateSnapshot:
    payload = copy.deepcopy(state)
    return insert_state_snapshot(
        StateSnapshot(
            id=str(uuid4()),
            run_id=run_id,
            step=_next_step(run_id) if step is None else step,
            label=label,
            state_hash=_hash_state(payload),
            state=payload,
            created_at=now_iso(),
        )
    )


def get_state_snapshots(run_id: str) -> list[StateSnapshot]:
    return list_state_snapshots(run_id)


def get_state_diffs(run_id: str) -> list[StateDiffRecord]:
    return list_state_diffs(run_id)


def reset_all() -> None:
    """Test helper. Clears isolated state artifacts but leaves run metadata."""
    from storage import ensure_db

    ensure_db()
    with connect() as conn:
        conn.execute("DELETE FROM run_states")
        conn.execute("DELETE FROM state_snapshots")
        conn.execute("DELETE FROM state_diffs")


def _hash_state(state: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _next_step(run_id: str) -> int:
    return len(list_state_snapshots(run_id)) + 1


def _apply_operation(state: dict[str, Any], op: dict[str, Any]) -> None:
    kind = op.get("op")
    path = op.get("path", [])
    value = op.get("value")
    if not path:
        return
    if kind == "set":
        node = state
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value
    elif kind == "append":
        node = state
        for key in path[:-1]:
            node = node.setdefault(key, {})
        target = node.setdefault(path[-1], [])
        if isinstance(target, list):
            target.append(value)


def _diff(before: Any, after: Any, path: str, changes: list[dict[str, Any]]) -> None:
    if isinstance(before, dict) or isinstance(after, dict):
        before = before if isinstance(before, dict) else {}
        after = after if isinstance(after, dict) else {}
        for key in sorted(set(before) | set(after)):
            child = f"{path}.{key}" if path else str(key)
            _diff(before.get(key, _MISSING), after.get(key, _MISSING), child, changes)
        return
    if isinstance(before, list) or isinstance(after, list):
        before = before if isinstance(before, list) else []
        after = after if isinstance(after, list) else []
        for index in range(max(len(before), len(after))):
            child = f"{path}[{index}]"
            b = before[index] if index < len(before) else _MISSING
            a = after[index] if index < len(after) else _MISSING
            _diff(b, a, child, changes)
        return
    if before is not after and before != after:
        changes.append(
            {
                "path": path,
                "before": None if before is _MISSING else before,
                "after": None if after is _MISSING else after,
            }
        )
