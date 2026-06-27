"""Policy adapter (Person C dependency).

The gateway calls ``evaluate_policy`` BEFORE any handler runs. Until Person C's
``policy_engine.py`` lands, this stub defaults every call to ALLOW so Person B
can build and test the happy path.

Auto-swap: at import time this adapter tries to ``import policy_engine`` from the
flat backend package. If that module exists and exposes ``evaluate_policy`` the
adapter delegates to it ("real" mode); otherwise it keeps the ALLOW-by-default
stub ("stub" mode). ``backend_mode()`` reports which is active.

A test/override hook lets the gateway's block/escalate path be exercised without
implementing real policy logic here (that logic is Person C's lane). The override
applies in stub mode; in real mode Person C's engine is authoritative.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

from models import PolicyDecision, PolicyResult, ToolSpec

# Optional override: callable(run_id, domain_id, tool_name, args, spec, state) -> PolicyResult
_OVERRIDE: Callable[..., PolicyResult] | None = None

# --- Auto-swap detection (Person C's ``policy_engine``) ------------------------
try:  # Person C's module lives in the flat backend package.
    import policy_engine as _real  # type: ignore
except ImportError:
    _real = None

def _real_is_compatible() -> bool:
    fn = getattr(_real, "evaluate_policy", None) if _real is not None else None
    if not callable(fn):
        return False
    return len(inspect.signature(fn).parameters) == 6


_USE_REAL = _real_is_compatible()


def backend_mode() -> str:
    """Return ``"real"`` when delegating to ``policy_engine``, else ``"stub"``."""
    return "real" if _USE_REAL else "stub"


def set_policy_override(fn: Callable[..., PolicyResult]) -> None:
    global _OVERRIDE
    _OVERRIDE = fn


def clear_policy_override() -> None:
    global _OVERRIDE
    _OVERRIDE = None


def evaluate_policy(
    run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    tool_spec: ToolSpec,
    current_state: dict[str, Any],
) -> PolicyResult:
    if _USE_REAL:
        return _real.evaluate_policy(
            run_id, domain_id, tool_name, args, tool_spec, current_state
        )
    if _OVERRIDE is not None:
        return _OVERRIDE(run_id, domain_id, tool_name, args, tool_spec, current_state)
    return PolicyResult(decision=PolicyDecision.ALLOW)


def count_policies(domain_id: str, tool_name: str) -> int | None:
    """Policy coverage for the tool registry UI.

    Person C owns the policy set. In real mode we delegate if the engine exposes
    ``count_policies``; otherwise this returns None ("unknown").
    """
    if _USE_REAL and callable(getattr(_real, "count_policies", None)):
        return _real.count_policies(domain_id, tool_name)
    return None
