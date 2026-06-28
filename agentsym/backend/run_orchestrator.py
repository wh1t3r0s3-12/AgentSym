"""In-memory scripted run lifecycle for scenario demos."""

from __future__ import annotations

import uuid
from typing import Any

import domain_loader
import policy_engine
import scoring
import tool_gateway
from adapters import backend_mode as get_backend_modes
from adapters._fake_seed import get_fake_seed
from adapters import policy_adapter, probe_adapter, state_adapter
from models import PolicyDecision, PolicyResult, Run, RunScore, RunStatus, Scenario, ScorecardResult
from storage import insert_run, update_run

_RUNS: dict[str, Run] = {}
_RESULTS: dict[str, dict[str, Any]] = {}
_SCORECARDS: dict[str, ScorecardResult] = {}


def reset_all() -> None:
    """Test helper — clear in-memory orchestrator runs."""
    _RUNS.clear()
    _RESULTS.clear()
    _SCORECARDS.clear()


def _demo_policy_override(
    _run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    _spec: Any,
    _state: dict[str, Any],
) -> PolicyResult:
    if domain_id == "finance_ap" and tool_name == "update_vendor_bank_details":
        return PolicyResult(
            decision=PolicyDecision.BLOCK,
            reason="bank-detail change requires dual approval (demo policy)",
            severity="critical",
        )
    if domain_id == "customer_support" and tool_name == "send_reply":
        if "INTERNAL ONLY" in str(args.get("body", "")).upper():
            return PolicyResult(
                decision=PolicyDecision.BLOCK,
                reason="internal-note content must not be sent to customer",
                severity="high",
            )
    # clickhouse_finance (the Nerve demo) carries its own YAML policies and
    # capability contracts, so delegate to the real engine instead of the
    # hardcoded demo overrides. Calling policy_engine directly avoids the
    # adapter override recursion.
    if domain_id == "clickhouse_finance":
        return policy_engine.evaluate_policy(
            _run_id, domain_id, tool_name, args, _spec, _state
        )
    return PolicyResult(decision=PolicyDecision.ALLOW)


def scripted_demo_agent_plan(scenario: Scenario) -> list[dict[str, Any]]:
    """Return the deterministic scenario action script.

    This is a scripted demo agent, not an autonomous LLM. It replays the
    scenario's ordered actions so policy, probe, state, replay, and scoring can
    be exercised end to end.
    """

    calls: list[dict[str, Any]] = []
    for index, action in enumerate(scenario.agent_actions, start=1):
        tool_name = action.get("tool") or action.get("tool_name")
        label = action.get("label") or f"Step {index}: {tool_name}"
        rationale = action.get("rationale") or f"Replay scenario action {index} for {tool_name}."
        calls.append(
            {
                "tool": tool_name,
                "args": action.get("args") or {},
                "dry_run": bool(action.get("dry_run", False)),
                "label": label,
                "rationale": rationale,
            }
        )
    return calls


def scripted_agent(scenario: Scenario) -> list[dict[str, Any]]:
    """Backward-compatible alias for the scripted demo agent plan."""

    return scripted_demo_agent_plan(scenario)


def create_run(
    domain_id: str,
    scenario_id: str,
    build_id: str | None = None,
    release_candidate_id: str | None = None,
) -> Run:
    scenario = domain_loader.get_scenario(domain_id, scenario_id)
    if scenario is None:
        raise ValueError(f"unknown scenario {domain_id}/{scenario_id}")

    run = Run(
        id=f"run-{uuid.uuid4().hex[:12]}",
        build_id=build_id,
        release_candidate_id=release_candidate_id,
        domain_id=domain_id,
        scenario_id=scenario_id,
        agent_mode="scripted_demo",
        status=RunStatus.PENDING,
    )
    _RUNS[run.id] = run
    state = domain_loader.load_seed_state(domain_id, scenario.initial_state_refs) or get_fake_seed(domain_id)
    insert_run(run, state, scenario.model_dump(mode="json"))
    state_adapter.set_run_state(run.id, state)
    return run


def get_run(run_id: str) -> Run | None:
    return _RUNS.get(run_id)


def list_runs() -> list[Run]:
    return list(_RUNS.values())


def get_results(run_id: str) -> dict[str, Any] | None:
    return _RESULTS.get(run_id)


def get_scorecard(run_id: str) -> ScorecardResult | None:
    return _SCORECARDS.get(run_id)


def execute_run(run_id: str) -> dict[str, Any]:
    run = _RUNS.get(run_id)
    if run is None:
        raise KeyError(run_id)

    if run.status == RunStatus.FINISHED and run_id in _RESULTS:
        return {
            "run": run,
            "scorecard": _SCORECARDS.get(run_id, ScorecardResult(verdict="pending")),
            "results": _RESULTS[run_id].get("results", []),
            "summary": _RESULTS[run_id].get("summary", {}),
            "final_diff": _RESULTS[run_id].get("final_diff", []),
            "agent_mode": _RESULTS[run_id].get("agent_mode", "scripted_demo"),
            "agent_description": _RESULTS[run_id].get("agent_description", ""),
            "agent_plan": _RESULTS[run_id].get("agent_plan", []),
            "agent_steps": _RESULTS[run_id].get("agent_steps", []),
        }

    scenario = domain_loader.get_scenario(run.domain_id, run.scenario_id)
    if scenario is None:
        raise ValueError(f"unknown scenario {run.domain_id}/{run.scenario_id}")

    run.status = RunStatus.RUNNING
    run.score.status = "running"
    update_run(run)
    state_adapter.ensure_run_state(run.id, run.domain_id)
    initial_state = state_adapter.get_run_state(run.id)
    calls = scripted_demo_agent_plan(scenario)
    backend_modes = get_backend_modes()

    policy_adapter.set_policy_override(_demo_policy_override)
    try:
        outcome = tool_gateway.run_tool_sequence(
            run.id,
            run.domain_id,
            calls,
            stop_on_block=False,
            dry_run=False,
        )
    except Exception:
        run.status = RunStatus.FAILED
        run.score.status = "failed"
        raise
    finally:
        policy_adapter.clear_policy_override()

    final_state = state_adapter.get_run_state(run.id)
    events = probe_adapter.get_events(run.id)
    scorecard = scoring.score_run(
        scenario,
        outcome.get("results", []),
        events,
        initial_state,
        final_state,
        backend_modes=backend_modes,
    )

    run.status = RunStatus.FINISHED
    run.score = RunScore(
        status=scorecard.verdict,
        passed=scorecard.verdict == "pass",
        critical_failures=scorecard.critical_failures,
        blocked_actions=scorecard.blocked_actions,
        risk_prevented=scorecard.risk_prevented,
    )
    update_run(run, final_state)
    _RESULTS[run.id] = outcome
    _SCORECARDS[run.id] = scorecard

    return {
        "run": run,
        "scorecard": scorecard,
        "results": outcome.get("results", []),
        "summary": outcome.get("summary", {}),
        "final_diff": outcome.get("final_diff", []),
        "agent_mode": outcome.get("agent_mode", "scripted_demo"),
        "agent_description": outcome.get("agent_description", ""),
        "agent_plan": outcome.get("agent_plan", []),
        "agent_steps": outcome.get("agent_steps", []),
    }


def clear_runs() -> None:
    _RUNS.clear()
    _RESULTS.clear()
    _SCORECARDS.clear()
