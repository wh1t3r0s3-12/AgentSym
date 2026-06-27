"""Probe adapter (Person C dependency).

The gateway forwards one event per tool call (allowed, blocked, or escalated).
Until Person C's ``probe.py`` lands, events are appended to an in-memory list so
Person B can verify that every call produces an event.

Auto-swap: at import time this adapter tries to ``import probe`` from the flat
backend package. If that module exists and exposes an append/record callable
(``append_event``, ``record_event``, or ``record``) the adapter delegates to it
("real" mode); otherwise it keeps the in-memory list ("stub" mode).
``backend_mode()`` reports which is active.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

_EVENTS: list[dict[str, Any]] = []

# --- Auto-swap detection (Person C's ``probe``) --------------------------------
# Accept any of these names for the append/record entry point, in priority order.
_APPEND_CANDIDATES = ("append_event", "record_event", "record")

try:  # Person C's module lives in the flat backend package.
    import probe as _real  # type: ignore
except ImportError:
    _real = None


def _resolve_real_append() -> Callable[..., Any] | None:
    if _real is None:
        return None
    for name in _APPEND_CANDIDATES:
        fn = getattr(_real, name, None)
        if callable(fn) and _is_dict_event_sink(fn):
            return fn
    return None


def _is_dict_event_sink(fn: Callable[..., Any]) -> bool:
    signature = inspect.signature(fn)
    if len(signature.parameters) != 1:
        return False
    param = next(iter(signature.parameters.values()))
    annotation = param.annotation
    if annotation is inspect.Signature.empty:
        return True
    return annotation in {dict, dict[str, Any], "dict", "dict[str, Any]"}


_REAL_APPEND = _resolve_real_append()
_USE_REAL = _REAL_APPEND is not None


def backend_mode() -> str:
    """Return ``"real"`` when delegating to ``probe``, else ``"stub"``."""
    return "real" if _USE_REAL else "stub"


def append_event(event: dict[str, Any]) -> None:
    if _USE_REAL:
        _REAL_APPEND(event)
        return
    _EVENTS.append(event)


def get_events(run_id: str | None = None) -> list[dict[str, Any]]:
    if _USE_REAL and callable(getattr(_real, "get_events", None)):
        return _real.get_events(run_id)
    if run_id is None:
        return list(_EVENTS)
    return [e for e in _EVENTS if e.get("run_id") == run_id]


def reset() -> None:
    """Test helper. Clears recorded events (delegates if real exposes ``reset``)."""
    if _USE_REAL and callable(getattr(_real, "reset", None)):
        _real.reset()
        return
    _EVENTS.clear()
