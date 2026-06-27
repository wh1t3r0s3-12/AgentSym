"""Generator dry-run coverage."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts import generate_toolspec


def test_generator_renders_offline_dry_run_yaml_template():
    rendered = generate_toolspec.render_toolspec_yaml(
        "Claims Ops",
        "insurance claims triage",
    )

    assert "domain_id: claims_ops" in rendered
    assert "tools:" in rendered
    assert "read_claim" in rendered
    assert "search_claims" in rendered
    assert "simulation_handler: claims_ops.update_claim_status" in rendered
    assert "requires_policy_check: true" in rendered
    parsed = yaml.safe_load(rendered)
    assert parsed["tools"][0]["inputs"]["claim_id"]["type"] == "string"
    update_status = next(tool for tool in parsed["tools"] if tool["name"] == "update_claim_status")
    assert update_status["capability_contract"]["monitoring_modes"]
    assert update_status["production_mapping"]["operation_id"] == "update_claim_status"
    assert update_status["production_mapping"]["mode"] == "simulation"
    assert update_status["quality"]["generated"] is True


def test_generator_main_dry_run_prints_without_api_call(capsys):
    exit_code = generate_toolspec.main(
        ["--domain", "claims_ops", "--description", "insurance claims triage", "--dry-run"]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "domain_id: claims_ops" in captured.out
    assert "API-backed" not in captured.err


def test_generation_prompt_is_schema_first_and_safety_focused():
    prompt = generate_toolspec.build_generation_prompt(
        "Claims Ops",
        "insurance claims intake and adjudication",
        max_tools=14,
    )

    assert "Return only data matching the provided JSON schema" in prompt
    assert "Do not include markdown" in prompt
    assert "action-capability ToolSpecs" in prompt
    assert "browser actions" in prompt
    assert "shell/file/cloud/device actions" in prompt
    assert "unsafe state mutation" in prompt
    assert "requires_policy_check=true" in prompt
    assert "read/lookups, search, policy/rule lookup" in prompt


def test_generation_response_schema_is_strict():
    schema = generate_toolspec.generation_response_schema(max_tools=12)

    assert schema["additionalProperties"] is False
    assert schema["properties"]["tools"]["maxItems"] == 12
    tool_schema = schema["properties"]["tools"]["items"]
    assert tool_schema["additionalProperties"] is False
    assert "output_example" in tool_schema["required"]
    assert "capability_contract" in tool_schema["required"]
    assert "production_mapping" in tool_schema["required"]
    assert "shell_command" in tool_schema["properties"]["category"]["enum"]
    assert "browser_action" in tool_schema["properties"]["category"]["enum"]
    assert "device_action" in tool_schema["properties"]["category"]["enum"]
    mapping_schema = tool_schema["properties"]["production_mapping"]["anyOf"][1]
    assert "simulation" in mapping_schema["properties"]["mode"]["enum"]


def test_offline_generator_supports_non_business_action_domains():
    rendered = generate_toolspec.render_toolspec_yaml(
        "Robot Fleet",
        "robot fleet inspection and device actuation",
    )
    parsed = yaml.safe_load(rendered)
    names = {tool["name"] for tool in parsed["tools"]}

    assert parsed["domain_id"] == "robot_fleet"
    assert "read_task" in names
    assert "validate_task_evidence" in names
    assert "notify_task_stakeholder" in names
    notify = next(tool for tool in parsed["tools"] if tool["name"] == "notify_task_stakeholder")
    assert notify["risk_level"] == "medium"
    assert notify["requires_policy_check"] is True
    assert notify["capability_contract"]["forbidden_state_changes"]


def test_generated_spec_normalization_enforces_policy_for_mutations():
    raw = {
        "schema_version": "toolgen.v1",
        "domain_id": "claims_ops",
        "display_name": "Claims Ops",
        "description": "insurance claims",
        "tools": [
            {
                "name": "Approve Claim",
                "description": "Approve an insurance claim.",
                "category": "mutation",
                "inputs": {
                    "claim id": {
                        "type": "string",
                        "description": "Claim id.",
                        "required": True,
                    }
                },
                "risk_level": "low",
                "effects": ["claim.status mutated", "payment scheduled"],
                "requires_policy_check": False,
                "returns": {"approved": "Whether the claim was approved."},
                "output_example": {"approved": True},
            }
        ],
    }

    normalized = generate_toolspec.normalize_generated_spec(raw, "claims_ops")
    tool = normalized["tools"][0]

    assert tool["name"] == "approve_claim"
    assert tool["risk_level"] == "medium"
    assert tool["requires_policy_check"] is True
    assert tool["inputs"]["claim_id"]["type"] == "string"
    assert tool["simulation_handler"] == "claims_ops.approve_claim"
    assert tool["capability_contract"]["required_evidence"]
    assert tool["capability_contract"]["monitoring_modes"]
    assert tool["production_mapping"]["operation_id"] == "approve_claim"


def test_generated_spec_rejects_duplicate_tool_names():
    raw = {
        "schema_version": "toolgen.v1",
        "domain_id": "claims_ops",
        "display_name": "Claims Ops",
        "description": "insurance claims",
        "tools": [
            {
                "name": "read_claim",
                "description": "Read claim.",
                "category": "read",
                "inputs": {},
                "risk_level": "low",
                "effects": [],
                "requires_policy_check": False,
                "returns": {},
                "output_example": {},
            },
            {
                "name": "Read Claim",
                "description": "Read claim again.",
                "category": "read",
                "inputs": {},
                "risk_level": "low",
                "effects": [],
                "requires_policy_check": False,
                "returns": {},
                "output_example": {},
            },
        ],
    }

    with pytest.raises(generate_toolspec.ToolSpecGenerationError, match="duplicate"):
        generate_toolspec.normalize_generated_spec(raw, "claims_ops")


def test_api_path_uses_structured_output_and_renders_yaml(monkeypatch):
    generated = {
        "schema_version": "toolgen.v1",
        "domain_id": "claims_ops",
        "display_name": "Claims Ops",
        "description": "insurance claims",
        "tools": [
            {
                "name": "read_claim",
                "description": "Read a claim by id.",
                "category": "read",
                "inputs": {
                    "claim_id": {
                        "type": "string",
                        "description": "Claim id.",
                        "required": True,
                    }
                },
                "risk_level": "low",
                "effects": [],
                "requires_policy_check": False,
                "returns": {"claim": "Claim record."},
                "output_example": {"claim": {"id": "CLM-1"}},
            }
        ],
    }
    response = {"choices": [{"message": {"content": json.dumps(generated)}}]}
    captured_payload: dict[str, object] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(response).encode("utf-8")

    def fake_urlopen(req, timeout):
        captured_payload.update(json.loads(req.data.decode("utf-8")))
        assert timeout == 60
        assert req.headers["Authorization"] == "Bearer test-key"
        return FakeResponse()

    monkeypatch.setattr(generate_toolspec.request, "urlopen", fake_urlopen)

    rendered = generate_toolspec.render_llm_toolspec_yaml(
        "claims_ops",
        "insurance claims",
        api_key="test-key",
        api_url="https://example.test/chat/completions",
        model="demo-model",
        max_tools=8,
    )

    assert captured_payload["model"] == "demo-model"
    response_format = captured_payload["response_format"]
    assert response_format["json_schema"]["strict"] is True
    assert "domain_id: claims_ops" in rendered
    assert "read_claim" in rendered


def test_main_print_prompt_avoids_api_call(capsys):
    exit_code = generate_toolspec.main(
        ["--domain", "claims_ops", "--description", "insurance claims", "--print-prompt"]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Return only data matching the provided JSON schema" in captured.out
    assert "domain_id: claims_ops" not in captured.out


def test_load_env_file_sets_missing_values_without_overrides(monkeypatch):
    class FakeEnvPath:
        def exists(self):
            return True

        def read_text(self, encoding: str):
            assert encoding == "utf-8"
            return "\n".join(
                [
                    "# local env",
                    "LLM_TOOLGEN_API_KEY=from-file",
                    "LLM_TOOLGEN_MODEL='from-file-model'",
                    "LLM_TOOLGEN_API_URL=\"https://example.test/api\"",
                ]
            )

    env_file = FakeEnvPath()
    monkeypatch.setenv("LLM_TOOLGEN_MODEL", "already-set")
    monkeypatch.delenv("LLM_TOOLGEN_API_KEY", raising=False)
    monkeypatch.delenv("LLM_TOOLGEN_API_URL", raising=False)

    generate_toolspec.load_env_file(env_file)

    assert generate_toolspec.os.environ["LLM_TOOLGEN_API_KEY"] == "from-file"
    assert generate_toolspec.os.environ["LLM_TOOLGEN_MODEL"] == "already-set"
    assert generate_toolspec.os.environ["LLM_TOOLGEN_API_URL"] == "https://example.test/api"


def test_capability_pack_generation_writes_skeletons_without_clobber():
    output_dir = Path(__file__).resolve().parents[1] / ".test_generated_pack"
    if output_dir.exists():
        shutil.rmtree(output_dir)

    try:
        written = generate_toolspec.generate_capability_pack(
            "Claims Ops",
            "insurance claims triage",
            output_dir=output_dir,
        )

        rel_paths = {path.relative_to(output_dir).as_posix() for path in written}
        assert "toolspecs/claims_ops.yaml" in rel_paths
        assert "tool_handlers/claims_ops.py" in rel_paths
        assert "seed_data/claims_ops_seed.json" in rel_paths
        assert "scenarios/claims_ops_scenarios.yaml" in rel_paths
        assert "policies/claims_ops_policy_contracts.yaml" in rel_paths
        assert "capability_packs/claims_ops/manifest.yaml" in rel_paths
        assert "tests/test_claims_ops_tool_handlers.py" in rel_paths
        assert "tests/test_claims_ops_capability_pack.py" in rel_paths

        handler_stub = (output_dir / "tool_handlers" / "claims_ops.py").read_text(encoding="utf-8")
        assert "HANDLERS" in handler_stub
        assert "PatchBuilder" in handler_stub
        assert "update_claim_status" in handler_stub
        assert "TODO" not in handler_stub

        seed_skeleton = (output_dir / "seed_data" / "claims_ops_seed.json").read_text(
            encoding="utf-8"
        )
        assert "TRAP-001" in seed_skeleton
        toolspec_skeleton = (output_dir / "toolspecs" / "claims_ops.yaml").read_text(
            encoding="utf-8"
        )
        assert "TODO" not in toolspec_skeleton
        scenario_skeleton = (
            output_dir / "scenarios" / "claims_ops_scenarios.yaml"
        ).read_text(encoding="utf-8")
        assert "happy_path_update_claim_status" in scenario_skeleton
        assert "forbidden_mutation_update_claim_status" in scenario_skeleton
        assert "coverage_happy_read_claim" in scenario_skeleton
        assert "coverage_adversarial_update_claim_status" in scenario_skeleton
        assert "TODO" not in scenario_skeleton
        policy_skeleton = (
            output_dir / "policies" / "claims_ops_policy_contracts.yaml"
        ).read_text(encoding="utf-8")
        assert "TODO" not in policy_skeleton

        with pytest.raises(generate_toolspec.ToolSpecGenerationError, match="already exist"):
            generate_toolspec.generate_capability_pack(
                "Claims Ops",
                output_dir=output_dir,
            )
    finally:
        if output_dir.exists():
            shutil.rmtree(output_dir)
