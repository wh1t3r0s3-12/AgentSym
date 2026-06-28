from __future__ import annotations

import pytest

import storage
from adapters import policy_adapter, probe_adapter, state_adapter


def _clear_cicd_artifacts():
    storage.ensure_db()
    import runtime_policy_store

    runtime_policy_store.ensure_table()
    with storage.connect() as conn:
        for table in (
            "policy_suggestions",
            "policy_versions",
            "regression_candidates",
            "production_events",
            "production_incidents",
            "build_runtime_policies",
            "custom_tool_contracts",
        ):
            conn.execute(f"DELETE FROM {table}")
    import tool_registry

    tool_registry._CACHE.clear()


@pytest.fixture(autouse=True)
def _clean_lane_state():
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    _clear_cicd_artifacts()
    yield
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    _clear_cicd_artifacts()
