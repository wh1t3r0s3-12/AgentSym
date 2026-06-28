from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

import storage
from adapters import policy_adapter, probe_adapter, state_adapter


@pytest.fixture(scope="session", autouse=True)
def _sweep_isolated_test_dbs():
    """Delete isolated per-test SQLite files after the suite runs.

    Tests that monkeypatch ``storage.DB_PATH`` create ``_test_tool_boundary_*``
    files; sweep both the OS temp dir and the backend dir (to clean historical
    strays) so the repo never accumulates demo-polluting artifacts.
    """
    yield
    backend_dir = Path(__file__).resolve().parent.parent
    for base in {Path(tempfile.gettempdir()), backend_dir}:
        for leftover in base.glob("_test_tool_boundary_*.sqlite3*"):
            try:
                leftover.unlink()
            except OSError:
                pass


def _clear_cicd_artifacts():
    storage.ensure_db()
    import run_orchestrator
    import runtime_policy_store

    run_orchestrator.reset_all()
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


def _clear_activated_scenarios():
    import domain_loader

    # In-memory regression activations must not leak across tests.
    domain_loader._ACTIVATED_SCENARIOS.clear()


@pytest.fixture(autouse=True)
def _clean_lane_state():
    import auth

    # Always start/end on the default tenant so a test that switches tenants
    # cannot leak its context into the next test (ContextVar is process-global).
    auth.set_current_tenant(auth.DEFAULT_TENANT)
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    _clear_cicd_artifacts()
    _clear_activated_scenarios()
    yield
    auth.set_current_tenant(auth.DEFAULT_TENANT)
    state_adapter.reset_all()
    probe_adapter.reset()
    policy_adapter.clear_policy_override()
    _clear_cicd_artifacts()
    _clear_activated_scenarios()
