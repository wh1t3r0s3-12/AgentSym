from __future__ import annotations

import pytest

from adapters import policy_adapter, probe_adapter, state_adapter


@pytest.fixture(autouse=True)
def _clean_lane_state():
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    yield
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
