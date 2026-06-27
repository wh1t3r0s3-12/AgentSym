from __future__ import annotations

import pytest

import storage
from adapters import policy_adapter, probe_adapter, state_adapter


def _clear_cicd_artifacts():
    storage.ensure_db()
    with storage.connect() as conn:
        for table in (
            "policy_suggestions",
            "policy_versions",
            "regression_candidates",
            "production_events",
            "production_incidents",
        ):
            conn.execute(f"DELETE FROM {table}")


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
