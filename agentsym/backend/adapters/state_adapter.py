"""Run-state adapter (Person A dependency).

Owns the *contract* the gateway uses to read/mutate isolated per-run state:

    ensure_run_state(run_id, domain_id)
    get_run_state(run_id) -> dict          # deep copy, safe to read
    apply_state_patch(run_id, patch) -> (before, after)
    diff_state(before, after) -> list[change]

State patch format (the shared contract handlers produce):

    {
        "operations": [
            {"op": "set",    "path": ["invoices", "INV-001", "status"], "value": "approved"},
            {"op": "append", "path": ["payment_approvals"],            "value": {...}},
        ]
    }

The body below is a local in-memory stub seeded from ``_fake_seed`` so Person B
can work before Person A's ``state_store.py`` exists.

Auto-swap: at import time this adapter tries to ``import state_store`` from the
flat backend package. If that module exists and exposes the expected callables
(``ensure_run_state``, ``get_run_state``, ``apply_state_patch``, ``diff_state``)
the adapter delegates to it ("real" mode); otherwise it keeps the in-memory stub
("stub" mode). ``backend_mode()`` reports which is active. The gateway never
changes — Person A's module is picked up automatically when it lands.
"""

from __future__ import annotations

import copy
from typing import Any

from ._fake_seed import get_fake_seed

_RUN_STATES: dict[str, dict[str, Any]] = {}

_MISSING = object()

# --- Auto-swap detection (Person A's ``state_store``) --------------------------
# Functions the real module must expose for us to delegate to it.
_REQUIRED_REAL_FUNCS = ("ensure_run_state", "get_run_state", "apply_state_patch", "diff_state")

try:  # Person A's module lives in the flat backend package.
    import state_store as _real  # type: ignore
except ImportError:
    _real = None


def _real_is_valid() -> bool:
    return _real is not None and all(
        callable(getattr(_real, name, None)) for name in _REQUIRED_REAL_FUNCS
    )


_USE_REAL = _real_is_valid()


def backend_mode() -> str:
    """Return ``"real"`` when delegating to ``state_store``, else ``"stub"``."""
    return "real" if _USE_REAL else "stub"


def ensure_run_state(run_id: str, domain_id: str) -> None:
    """Create isolated run state if it does not exist yet.

    In integration, Person A creates run state at ``POST /runs``; this becomes a
    no-op when the run already exists.
    """
    if _USE_REAL:
        return _real.ensure_run_state(run_id, domain_id)
    if run_id not in _RUN_STATES:
        _RUN_STATES[run_id] = copy.deepcopy(get_fake_seed(domain_id))


def get_run_state(run_id: str) -> dict[str, Any]:
    if _USE_REAL:
        return _real.get_run_state(run_id)
    return copy.deepcopy(_RUN_STATES.get(run_id, {}))


def set_run_state(run_id: str, state: dict[str, Any]) -> None:
    """Seed or replace an isolated run state for simulations and tests."""
    if _USE_REAL and callable(getattr(_real, "set_run_state", None)):
        return _real.set_run_state(run_id, state)
    _RUN_STATES[run_id] = copy.deepcopy(state)


def apply_state_patch(run_id: str, patch: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if _USE_REAL:
        return _real.apply_state_patch(run_id, patch)
    before = copy.deepcopy(_RUN_STATES.get(run_id, {}))
    after = copy.deepcopy(before)
    for op in (patch or {}).get("operations", []):
        _apply_operation(after, op)
    _RUN_STATES[run_id] = after
    return before, copy.deepcopy(after)


def diff_state(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    if _USE_REAL:
        return _real.diff_state(before, after)
    changes: list[dict[str, Any]] = []
    _diff(before, after, "", changes)
    return changes


def reset_all() -> None:
    """Test helper. Clears all run state (stub mode only; no-op in real mode)."""
    if _USE_REAL and callable(getattr(_real, "reset_all", None)):
        return _real.reset_all()
    _RUN_STATES.clear()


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
        for i in range(max(len(before), len(after))):
            child = f"{path}[{i}]"
            b = before[i] if i < len(before) else _MISSING
            a = after[i] if i < len(after) else _MISSING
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
