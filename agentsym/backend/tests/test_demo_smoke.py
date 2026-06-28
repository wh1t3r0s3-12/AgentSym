"""End-to-end smoke test for the 5-minute judge demo path.

Walks the exact surfaces the demo script touches, using real route functions and
the built-in scripted agent (no external provider / API keys required):

  Step 1  Agent Lab     -> run bad agent + auto-improve (improvement loop)
  Step 2  Failed replay -> scorecard + replay timeline + counterfactual
  Step 3  Control Room  -> deploy gate + certification report
  Step 4  Policy Bench  -> list/apply learned policy artifacts

If any of these break, the demo breaks; this guards the narrative.
"""

from __future__ import annotations

import app as backend_app
from adapters import state_adapter
from models import DeployGateStatus, RunStatus
from storage import list_runs_for_build

BUILD_ID = "smoke-finance_ap"
DOMAIN_ID = "finance_ap"

VALID_GATE_DECISIONS = {status.value for status in DeployGateStatus}


def _run_improvement_loop() -> dict:
    # Mirrors the proven volume profile so policy hardening reliably occurs
    # (round 1 runs "open", later rounds apply learned policies).
    return backend_app.improvement_loop.run_improvement_loop(
        {
            "domain_id": DOMAIN_ID,
            "build_id": BUILD_ID,
            "run_count": 8,
            "iterations": 3,
            "concurrency": 8,
            "max_candidates": 12,
            "reset_learned_policies": True,
            "fast_mode": True,
            "use_scripted_agent": True,
        }
    )


def test_demo_path_end_to_end():
    # --- Step 1: Agent Lab — bad agent -> auto-improve -------------------------
    result = _run_improvement_loop()
    assert result["status"] == "completed"
    assert len(result["progress"]) == 3
    assert result["summary"]["completed_runs"] >= 1
    # Improvement = policy document hardening, not model retraining.
    assert result["summary"]["policies_applied"] >= 1
    assert result["deploy_gate"]["decision"] in VALID_GATE_DECISIONS

    # --- Step 2: Failed run replay --------------------------------------------
    runs = list_runs_for_build(BUILD_ID)
    assert runs, "improvement loop should have produced runs for the build"

    sample = next(
        (r for r in runs if r.status in {RunStatus.FAILED, RunStatus.FINISHED}),
        runs[0],
    )
    scorecard = backend_app.get_scorecard(sample.id)
    assert scorecard is not None

    replay = backend_app.get_replay(sample.id)
    assert "timeline" in replay
    assert replay["build_id"] == BUILD_ID

    # "What if allowed?" counterfactual on a high-risk action preserves state.
    state_adapter.ensure_run_state("smoke-counterfactual", DOMAIN_ID)
    before = backend_app.get_run_state("smoke-counterfactual")["state"]
    counterfactual = backend_app.counterfactual_tool_call(
        "smoke-counterfactual",
        backend_app.ToolCallRequest(
            domain_id=DOMAIN_ID,
            tool="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
        ),
    )
    after = backend_app.get_run_state("smoke-counterfactual")["state"]
    assert counterfactual["state_preserved"] is True
    assert before == after

    # --- Step 3: Control Room — deploy gate + certification -------------------
    gate = backend_app.get_deploy_gate(BUILD_ID, DOMAIN_ID)
    assert gate["decision"] in VALID_GATE_DECISIONS
    assert gate["reasons"]

    report = backend_app.get_certification_report(BUILD_ID, DOMAIN_ID)
    assert report["build_id"] == BUILD_ID
    assert report["markdown"].startswith("# Certification Report")

    # --- Step 4: Policy Workbench — learned artifacts -------------------------
    runtime_policies = backend_app.list_runtime_policies(BUILD_ID, DOMAIN_ID)
    assert isinstance(runtime_policies, list)
    assert runtime_policies, "auto-applied policies should be visible in the workbench"

    suggestions = backend_app.list_policy_suggestions()
    assert isinstance(suggestions, list)


def test_demo_baseline_domains_load():
    """Both demo packs must load — the cross-domain claim depends on it."""
    for domain_id in (DOMAIN_ID, "customer_support"):
        scenarios = backend_app.get_scenarios(domain_id)
        tools = backend_app.get_tools(domain_id)
        assert scenarios, f"{domain_id} should expose scenarios"
        assert tools, f"{domain_id} should expose tools"


def test_hackathon_demo_loop_runs_release_to_incident_to_regression():
    result = backend_app.run_hackathon_demo_loop(
        backend_app.HackathonDemoLoopRequest(
            domain_id=DOMAIN_ID,
            build_id="hackathon-smoke-finance",
            release_candidate_id="rc-smoke",
            run_count=2,
            iterations=1,
            concurrency=2,
        )
    )

    assert result["status"] == "completed"
    assert result["build"]["build_id"] == "hackathon-smoke-finance"
    assert result["gate_before"]["decision"] in VALID_GATE_DECISIONS
    assert result["gate_after"]["decision"] in VALID_GATE_DECISIONS
    assert result["final_gate"]["decision"] in VALID_GATE_DECISIONS
    assert {step["step"] for step in result["timeline"]} >= {
        "build_registered",
        "simulation",
        "production_monitoring",
        "regression_loop",
    }

    incident = result["production_incident"]["incident"]
    assert incident["build_id"] == "hackathon-smoke-finance"
    assert result["incident_replay"]["summary"]["incident_id"] == incident["incident_id"]
    assert result["production_regression"]["source_type"] == "production_incident"
    assert result["production_policy_suggestion"]["source_type"] == "production_incident"
    assert result["artifacts"]["regressions"]


def test_hackathon_demo_loop_caps_requested_work(monkeypatch):
    captured = {}

    def fake_improvement_loop(payload):
        captured.update(payload)
        return {
            "status": "completed",
            "summary": {
                "completed_runs": 0,
                "regressions_created": 0,
                "policies_applied": 0,
            },
        }

    monkeypatch.setattr(backend_app.improvement_loop, "run_improvement_loop", fake_improvement_loop)

    result = backend_app.run_hackathon_demo_loop(
        backend_app.HackathonDemoLoopRequest(
            build_id="hackathon-cap-smoke",
            iterations=99,
            run_count=999,
            concurrency=99,
            include_production_incident=False,
        )
    )

    assert captured["iterations"] == 3
    assert captured["run_count"] == 8
    assert captured["concurrency"] == 8
    assert result["production_incident"] is None
