"""Generator dry-run coverage."""

from __future__ import annotations

import json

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
    assert "money/data mutation" in prompt
    assert "requires_policy_check=true" in prompt
    assert "read/lookups, search, policy/rule lookup" in prompt


def test_generation_response_schema_is_strict():
    schema = generate_toolspec.generation_response_schema(max_tools=12)

    assert schema["additionalProperties"] is False
    assert schema["properties"]["tools"]["maxItems"] == 12
    tool_schema = schema["properties"]["tools"]["items"]
    assert tool_schema["additionalProperties"] is False
    assert "output_example" in tool_schema["required"]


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
