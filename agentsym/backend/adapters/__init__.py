"""Cross-lane adapters for the Person B fake-tool gateway.

The gateway depends on Person A (run state) and Person C (policy + probe). Until
those land, these adapters provide local stub implementations behind stable
function names. Each adapter auto-detects its real teammate module at import time
and delegates when present, otherwise keeps the stub — so the gateway is unchanged
when Person A/C land.

``backend_mode()`` here aggregates each adapter's mode for quick visibility:

    >>> from adapters import backend_mode
    >>> backend_mode()
    {"state": "stub", "policy": "stub", "probe": "stub"}
"""

from . import policy_adapter, probe_adapter, state_adapter


def backend_mode() -> dict[str, str]:
    """Aggregate per-adapter backend mode (``"real"`` or ``"stub"``)."""
    return {
        "state": state_adapter.backend_mode(),
        "policy": policy_adapter.backend_mode(),
        "probe": probe_adapter.backend_mode(),
    }


__all__ = ["state_adapter", "policy_adapter", "probe_adapter", "backend_mode"]
