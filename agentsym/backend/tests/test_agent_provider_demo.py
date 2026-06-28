from __future__ import annotations

import importlib.util
from pathlib import Path


def _provider_module():
    app_path = Path(__file__).resolve().parents[2] / "agent_provider_demo" / "app.py"
    spec = importlib.util.spec_from_file_location("agent_provider_demo_app", app_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_provider_lists_real_world_engine_emulators():
    provider = _provider_module()

    engines = provider.list_engines()["engines"]
    engine_ids = {engine["engine_id"] for engine in engines}
    sample = provider.engine_sample_event("erp_payments")

    assert {"erp_payments", "support_desk", "browser_ops", "filesystem_ops"} <= engine_ids
    assert sample["ok"] is True
    assert sample["domain_id"] == "finance_ap"
    assert sample["decision"] == "shadow_block"

