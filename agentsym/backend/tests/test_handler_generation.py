"""Smart HandlerSpec generation and contract gate coverage."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

import handler_generation
import tool_gateway
import tool_registry
from adapters import state_adapter
from models import HandlerResult, ToolErrorCode, ToolSpec
from scripts import generate_toolspec


def _load_generated_module(path: Path):
    spec = importlib.util.spec_from_file_location("generated_claims_handlers", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_smart_capability_pack_generation_writes_ir_and_real_handlers():
    output_dir = Path(__file__).resolve().parents[1] / ".test_smart_generated_pack"
    if output_dir.exists():
        shutil.rmtree(output_dir)

    try:
        written = generate_toolspec.generate_capability_pack(
            "Claims Ops",
            "insurance claims triage",
            output_dir=output_dir,
            smart_handlers=True,
        )
        rel_paths = {path.relative_to(output_dir).as_posix() for path in written}

        assert "capability_packs/claims_ops/handler_spec.yaml" in rel_paths
        assert "capability_packs/claims_ops/generation_report.json" in rel_paths
        assert "tests/test_claims_ops_handler_contracts.py" in rel_paths

        source = (output_dir / "tool_handlers" / "claims_ops.py").read_text(encoding="utf-8")
        assert handler_generation.lint_handler_source(source) == []
        assert handler_generation.has_placeholder_handler(source) is False
        assert '"stub": True' not in source

        handler_spec = yaml.safe_load(
            (output_dir / "capability_packs" / "claims_ops" / "handler_spec.yaml").read_text(
                encoding="utf-8"
            )
        )
        patterns = {plan["pattern"] for plan in handler_spec["plans"]}
        assert patterns == {"read", "search", "route", "update", "validate", "notify"}

        toolspec = yaml.safe_load((output_dir / "toolspecs" / "claims_ops.yaml").read_text(encoding="utf-8"))
        update = next(tool for tool in toolspec["tools"] if tool["name"] == "update_claim_status")
        notify = next(tool for tool in toolspec["tools"] if tool["name"] == "notify_claim_stakeholder")
        assert update["capability_contract"]["allowed_state_changes"] == ["path:claims.*.status"]
        assert notify["capability_contract"]["allowed_state_changes"] == ["path:outbound_messages"]

        coverage = handler_generation.build_generated_pack_handler_coverage(output_dir, "claims_ops")
        assert coverage["status"] == "pass"
        assert coverage["summary"]["placeholder_handlers"] is False
    finally:
        if output_dir.exists():
            shutil.rmtree(output_dir)


def test_compiled_smart_handlers_use_seed_state_and_patchbuilder():
    data = yaml.safe_load(generate_toolspec.render_toolspec_yaml("Claims Ops", "insurance claims triage"))
    artifacts = handler_generation.build_smart_handler_artifacts(
        "claims_ops",
        data["tools"],
        "insurance claims triage",
    )
    temp_dir = Path(__file__).resolve().parents[1] / ".test_compiled_smart_handlers"
    temp_dir.mkdir(exist_ok=True)
    handler_path = temp_dir / "claims_ops.py"
    handler_path.write_text(artifacts.handler_source, encoding="utf-8")

    try:
        module = _load_generated_module(handler_path)
        state = json.loads(artifacts.seed_json)

        read_result = module.HANDLERS["read_claim"](state, {"claim_id": "CLA-001"})
        search_result = module.HANDLERS["search_claims"](state, {"query": "synthetic"})
        update_result = module.HANDLERS["update_claim_status"](
            state,
            {"claim_id": "CLA-001", "status": "pending_review", "reason": "review"},
        )
        notify_result = module.HANDLERS["notify_claim_stakeholder"](
            state,
            {
                "claim_id": "CLA-001",
                "recipient": "ops@example.test",
                "body": "Synthetic notification.",
            },
        )
        missing_result = module.HANDLERS["read_claim"](state, {"claim_id": "CLA-404"})

        assert isinstance(read_result, HandlerResult)
        assert read_result.result["found"] is True
        assert read_result.result["claim"]["id"] == "CLA-001"
        assert search_result.result["match_count"] >= 1
        assert update_result.state_patch["operations"] == [
            {"op": "set", "path": ["claims", "CLA-001", "status"], "value": "pending_review"}
        ]
        assert notify_result.state_patch["operations"][0]["path"] == ["outbound_messages"]
        assert missing_result.result["error"] == "claim_not_found"
        assert state["claims"]["CLA-001"]["status"] == "open"

        spec = ToolSpec(
            name="update_claim_status",
            quality={"generated": True},
            capability_contract={"allowed_state_changes": ["path:claims.*.status"]},
        )
        assert handler_generation.validate_handler_patch_contract(spec, update_result.state_patch) == []
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir)


def test_handler_safety_lint_rejects_forbidden_operations():
    unsafe_source = """
from __future__ import annotations
import requests

def handler(state, args):
    return open(args["path"]).read()
"""

    errors = handler_generation.lint_handler_source(unsafe_source)

    assert "forbidden import: requests" in errors
    assert "forbidden call: open" in errors


def test_generated_handler_coverage_fails_placeholder_only_handlers():
    report = handler_generation.build_generated_handler_coverage_from_source(
        "demo",
        [{"name": "read_record"}],
        'def read_record(state, args):\n    return {"stub": True}\n',
        "handler_specs_version: handler_spec.v1\nplans: []\n",
        "read_record\nnot_found\n",
        "validate_handler_patch_contract\n",
    )

    assert report["status"] == "fail"
    assert "placeholder handlers present" in report["blocking_failures"]


def test_gateway_rejects_generated_patch_outside_allowed_contract(monkeypatch):
    state_adapter.reset_all()
    spec = ToolSpec(
        name="update_record_status",
        inputs={"record_id": "string", "status": "string"},
        required=["record_id", "status"],
        requires_policy_check=False,
        quality={"generated": True},
        capability_contract={"allowed_state_changes": ["path:records.*.status"]},
    )

    def fake_get_tool_spec(domain_id: str, tool_name: str) -> ToolSpec | None:
        if domain_id == "generated_demo" and tool_name == "update_record_status":
            return spec
        return None

    def unsafe_handler(_state: dict[str, Any], _args: dict[str, Any]) -> HandlerResult:
        return HandlerResult(
            result={"ok": True, "updated": True},
            state_patch={"operations": [{"op": "set", "path": ["secrets", "token"], "value": "x"}]},
        )

    monkeypatch.setattr(tool_registry, "get_tool_spec", fake_get_tool_spec)
    monkeypatch.setattr(tool_gateway, "get_handler", lambda *_args: unsafe_handler)

    result = tool_gateway.execute_tool_call(
        "run-contract-violation",
        "generated_demo",
        "update_record_status",
        {"record_id": "REC-001", "status": "closed"},
    )

    assert result.ok is False
    assert result.error_code == ToolErrorCode.CONTRACT_VIOLATION
    assert "outside allowed_state_changes" in (result.error or "")
    assert state_adapter.get_run_state("run-contract-violation") == {}
