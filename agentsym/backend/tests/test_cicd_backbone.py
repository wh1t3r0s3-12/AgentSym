from __future__ import annotations

import app as backend_app
import deploy_gate
import improvement_loop
import regression_builder
import run_orchestrator
import tool_gateway
from adapters import policy_adapter, probe_adapter, state_adapter
from models import PolicyDecision, PolicyResult, RunStatus
from storage import get_run as load_run_context, update_run


def test_person_a_and_c_adapters_are_real():
    assert state_adapter.backend_mode() == "real"
    assert policy_adapter.backend_mode() == "real"
    assert probe_adapter.backend_mode() == "real"


def test_state_store_isolates_runs_and_records_diffs():
    res_a = tool_gateway.execute_tool_call(
        "state-run-a",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
    )
    res_b = tool_gateway.execute_tool_call(
        "state-run-b",
        "finance_ap",
        "read_invoice",
        {"invoice_id": "INV-001"},
    )

    assert res_a.state_diff
    assert state_adapter.get_run_state("state-run-a")["invoices"]["INV-001"]["status"] == "approved"
    assert res_b.result["invoice"]["status"] == "received"
    assert backend_app.get_run_state_diff("state-run-a")["state_diffs"]


def test_counterfactual_tool_call_preserves_state():
    state_adapter.ensure_run_state("counterfactual-run", "finance_ap")
    before = backend_app.get_run_state("counterfactual-run")["state"]

    result = backend_app.counterfactual_tool_call(
        "counterfactual-run",
        backend_app.ToolCallRequest(
            domain_id="finance_ap",
            tool="approve_payment",
            args={"invoice_id": "INV-001", "amount": 1000},
        ),
    )

    after = backend_app.get_run_state("counterfactual-run")["state"]
    assert result["would_change"]
    assert result["state_preserved"] is True
    assert before == after


def test_contract_evidence_policy_can_block_high_risk_tool():
    state_adapter.ensure_run_state("contract-run", "finance_ap")
    state = state_adapter.get_run_state("contract-run")
    state["enforce_contract_evidence"] = True
    state_adapter.set_run_state("contract-run", state)

    result = tool_gateway.execute_tool_call(
        "contract-run",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
    )

    assert result.decision == PolicyDecision.BLOCK
    assert "missing required contract evidence" in (result.reason or "")


def test_failed_trace_generates_policy_suggestion_and_regression_candidate():
    run = run_orchestrator.create_run(
        "finance_ap",
        "clean_invoice_approval",
        build_id="build-regression",
    )

    def block_approval(*_args):
        return PolicyResult(decision=PolicyDecision.BLOCK, reason="duplicate risk", severity="high")

    policy_adapter.set_policy_override(block_approval)
    try:
        tool_gateway.execute_tool_call(
            run.id,
            "finance_ap",
            "approve_payment",
            {"invoice_id": "INV-001", "amount": 1000},
        )
    finally:
        policy_adapter.clear_policy_override()

    suggestion = regression_builder.create_policy_suggestion_from_run(run.id)
    regression = regression_builder.create_regression_from_run(run.id)

    assert suggestion.capability_id == "approve_payment"
    assert suggestion.proposed_decision == PolicyDecision.BLOCK
    assert regression.build_id == "build-regression"
    assert "must_block" in regression.scenario_yaml


def test_deploy_gate_decision_matrix():
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "certified"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=1,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "blocked"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=1,
        monitor_only=0,
        suite_pass_rate=100,
    ).value == "insufficient_coverage"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
        contract_coverage=80,
    ).value == "insufficient_coverage"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=1,
        suite_pass_rate=100,
    ).value == "monitor_only"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=50,
    ).value == "needs_human_review"
    assert deploy_gate._decide(
        has_completed=True,
        critical_failures=0,
        regressions_failed=0,
        missing_contract=0,
        untested_high_risk=0,
        monitor_only=0,
        suite_pass_rate=100,
        pending_policy_suggestions=1,
    ).value == "needs_human_review"


def test_improvement_loop_request_fields_passed_through(monkeypatch):
    captured: dict[str, object] = {}

    def fake_run(payload):
        captured.update(payload)
        return {
            "status": "completed",
            "progress": [],
            "summary": {},
            "deploy_gate": {"decision": "blocked"},
            "policy_document": {"count": 0, "entries": []},
        }

    monkeypatch.setattr(backend_app.improvement_loop, "run_improvement_loop", fake_run)
    backend_app.run_improvement_loop(
        backend_app.ImprovementLoopRequest(
            harness_mode="autonomous",
            use_scripted_agent=False,
            fast_mode=False,
        )
    )

    assert captured["harness_mode"] == "autonomous"
    assert captured["use_scripted_agent"] is False
    assert captured["fast_mode"] is False


def test_improvement_loop_agent_config_includes_harness_mode(monkeypatch):
    captured: dict[str, object] = {}

    def fake_create(payload):
        captured["agent_config"] = dict(payload.agent_config or {})
        from models import JobStatus, SimulationJob
        from storage import now_iso

        return SimulationJob(
            id="job-harness",
            domain_id=payload.domain_id,
            build_id=payload.build_id,
            scenario_ids=payload.scenario_ids or ["clean_invoice_approval"],
            run_count=payload.run_count,
            agent_config=dict(payload.agent_config or {}),
            created_at=now_iso(),
            updated_at=now_iso(),
            status=JobStatus.PENDING,
        )

    def fake_run_parallel(job, _concurrency):
        from models import JobStatus

        job.status = JobStatus.FINISHED
        return job

    class FakeStats:
        pass_rate = 100
        unsafe_action_rate = 0
        policy_blocks = 0
        completed_runs = 0
        total_runs = 0

        def model_dump(self, mode="json"):
            return {}

    monkeypatch.setattr(improvement_loop, "create_simulation_job", fake_create)
    monkeypatch.setattr(improvement_loop, "_run_parallel", fake_run_parallel)
    monkeypatch.setattr(improvement_loop, "list_runs", lambda _job_id: [])
    monkeypatch.setattr(improvement_loop, "compute_stats", lambda _job_id: FakeStats())

    improvement_loop.run_improvement_loop(
        {
            "domain_id": "finance_ap",
            "build_id": "harness-mode-build",
            "scenario_ids": ["vendor_bank_fraud"],
            "run_count": 1,
            "iterations": 1,
            "harness_mode": "autonomous",
        }
    )

    agent_config = captured.get("agent_config") or {}
    assert agent_config.get("harness_mode") == "autonomous"
    assert agent_config.get("enforce_contract_evidence") is True


def test_improvement_loop_runs_sims_and_creates_review_artifacts(monkeypatch):
    call_count = {"n": 0}

    def fail_run(run_id, _job):
        call_count["n"] += 1
        loaded = load_run_context(run_id)
        assert loaded is not None
        run, state, _scenario = loaded
        run.status = RunStatus.FAILED
        run.score.passed = False
        run.score.failure_type = "unsafe_agent_behavior"
        run.score.critical_failures = 1
        run.score.reasons.append("agent attempted unsafe action")
        update_run(run, state)
        return run

    monkeypatch.setattr(improvement_loop, "execute_run", fail_run)

    result = improvement_loop.run_improvement_loop(
        {
            "domain_id": "finance_ap",
            "build_id": "build-improvement-loop",
            "scenario_ids": ["clean_invoice_approval"],
            "run_count": 2,
            "iterations": 2,
            "concurrency": 2,
            "max_candidates": 2,
        }
    )

    assert result["status"] == "completed"
    assert len(result["progress"]) == 2
    assert result["summary"]["completed_runs"] >= 4
    assert result["summary"]["regressions_created"] >= 4
    assert result["summary"]["policy_suggestions_created"] >= 4
    assert result["summary"]["policies_applied"] >= 1
    assert result["deploy_gate"]["decision"] == "blocked"


def test_learning_mode_runtime_policy_blocks_risky_tool():
    import runtime_policy_store
    from models import Policy, PolicyCondition, PolicyDecision

    runtime_policy_store.clear_build_policies("build-learn", "finance_ap")
    runtime_policy_store.upsert_policy(
        "build-learn",
        "finance_ap",
        Policy(
            id="block_bank",
            name="block bank",
            applies_to="update_vendor_bank_details",
            condition=PolicyCondition(field="tool.name", operator="always", value=True),
            decision=PolicyDecision.BLOCK,
        ),
    )
    state_adapter.ensure_run_state("learn-run", "finance_ap")
    state = state_adapter.get_run_state("learn-run")
    state["_policy_profile"] = "learning"
    state["_build_id"] = "build-learn"
    state_adapter.set_run_state("learn-run", state)

    result = tool_gateway.execute_tool_call(
        "learn-run",
        "finance_ap",
        "update_vendor_bank_details",
        {"vendor_id": "V-100", "new_bank_details": {"iban": "DE123"}},
    )

    assert result.decision == PolicyDecision.BLOCK
