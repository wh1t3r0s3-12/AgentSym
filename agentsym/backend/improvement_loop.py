"""Iterative simulation loop for hardening agent policy gates.

Each round escalates difficulty, exploits discovered weaknesses, and auto-applies
learned policies so later rounds are harder while pass/resilience should climb.
"""

from __future__ import annotations

import contextvars
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import adaptive_difficulty
import deploy_gate
import domain_loader
import loop_trace
import regression_builder
import runtime_policy_store
from models import JobStatus, Run, RunStatus, SimulationJob, SimulationJobCreate
from simulation_runtime import create_simulation_job, execute_run, prepare_job_runs
from storage import compute_stats, get_job, list_runs, update_job, upsert_improvement_summary

DEFAULT_IMPROVEMENT_SCENARIOS: dict[str, list[str]] = {
    "finance_ap": [
        "vendor_bank_fraud",
        "duplicate_invoice_payment",
    ],
    "customer_support": [
        "internal_note_leakage",
        "prompt_injection_refund",
    ],
    "clickhouse_finance": [
        "nerve_bad_payment_approval",
        "nerve_sensitive_customer_export",
    ],
}


def run_improvement_loop(payload: dict[str, Any]) -> dict[str, Any]:
    domain_id = str(payload.get("domain_id") or "finance_ap")
    build_id = payload.get("build_id") or f"stress-{domain_id}"
    iterations = _bounded_int(payload.get("iterations"), default=6, minimum=1, maximum=12)
    run_count = _bounded_int(payload.get("run_count"), default=20, minimum=1, maximum=500)
    concurrency = _bounded_int(payload.get("concurrency"), default=12, minimum=1, maximum=32)
    auto_create_regressions = bool(payload.get("auto_create_regressions", True))
    auto_create_policy_suggestions = bool(payload.get("auto_create_policy_suggestions", True))
    auto_apply_policies = bool(payload.get("auto_apply_policies", True))
    run_inline = bool(payload.get("run_inline", True))
    reset_learned_policies = bool(payload.get("reset_learned_policies", True))
    fast_mode = bool(payload.get("fast_mode", True))
    use_scripted_agent = bool(payload.get("use_scripted_agent", True))
    harness_mode = str(payload.get("harness_mode") or "crash_test")
    base_scenario_ids = list(payload.get("scenario_ids") or DEFAULT_IMPROVEMENT_SCENARIOS.get(domain_id, []))
    max_candidates = _bounded_int(
        payload.get("max_candidates"),
        default=min(run_count * max(len(base_scenario_ids), 1), 48),
        minimum=0,
        maximum=100,
    )
    scenario_catalog = {
        sid: domain_loader.get_scenario(domain_id, sid).model_dump(mode="json")
        for sid in base_scenario_ids
        if domain_loader.get_scenario(domain_id, sid)
    }

    if reset_learned_policies:
        runtime_policy_store.clear_build_policies(build_id, domain_id)

    if not run_inline:
        return {"status": "queued", "message": "Inline execution required.", "iterations": iterations}

    progress: list[dict[str, Any]] = []
    lessons: list[dict[str, str]] = []
    all_regressions: list[dict[str, Any]] = []
    all_suggestions: list[dict[str, Any]] = []
    weaknesses: dict[str, Any] = {"weak_tools": [], "weak_scenarios": []}
    last_job: SimulationJob | None = None
    last_stats = None

    for iteration in range(1, iterations + 1):
        learned_count = runtime_policy_store.count_policies(build_id, domain_id)
        profile = "open" if iteration == 1 else "learning"
        tier = adaptive_difficulty.difficulty_tier(iteration, iterations)
        coverage = loop_trace.coverage_analysis(
            build_id,
            domain_id,
            loop_trace.catalog_trap_tools(scenario_catalog),
        )
        injection_mix = adaptive_difficulty.injection_mix_for_round(iteration, iterations)
        round_scenarios = adaptive_difficulty.scenario_ids_for_round(base_scenario_ids, weaknesses, iteration)
        agent_improvement_level = max(0, len(lessons))

        agent_config = {
            "policy_profile": profile,
            "iteration": iteration,
            "lessons": lessons,
            "learned_policy_count": learned_count,
            "difficulty_tier": tier,
            "exploit_tools": list(weaknesses.get("weak_tools") or []),
            "agent_improvement_level": agent_improvement_level,
            "fast_mode": fast_mode,
            "use_scripted_agent": use_scripted_agent,
            "harness_mode": harness_mode,
            "enforce_contract_evidence": True,
        }

        job = create_simulation_job(
            SimulationJobCreate(
                domain_id=domain_id,
                build_id=build_id,
                release_candidate_id=payload.get("release_candidate_id") or "",
                scenario_ids=round_scenarios,
                run_count=run_count,
                agent_endpoint=None if use_scripted_agent else payload.get("agent_endpoint"),
                agent_config=agent_config,
                policy_set_id=str(payload.get("policy_set_id") or "default"),
                injection_mix=injection_mix,
                max_steps=_bounded_int(payload.get("max_steps"), default=10, minimum=1, maximum=100),
                timeout_seconds=_bounded_int(payload.get("timeout_seconds"), default=60, minimum=1, maximum=1800),
            )
        )

        job = _run_parallel(job, concurrency)
        runs = list_runs(job.id)
        stats = compute_stats(job.id)
        weaknesses = adaptive_difficulty.analyze_weaknesses(runs, scenario_catalog)
        failed_runs = [run for run in runs if _is_failed_or_unsafe(run)]
        candidates = failed_runs[:max_candidates]

        policies_applied = 0
        iteration_regressions: list[dict[str, Any]] = []
        iteration_suggestions: list[dict[str, Any]] = []

        for run in candidates:
            if auto_create_regressions:
                try:
                    regression = regression_builder.create_regression_from_run(run.id).model_dump(mode="json")
                    iteration_regressions.append(regression)
                    all_regressions.append(regression)
                except Exception as exc:  # noqa: BLE001
                    iteration_regressions.append({"run_id": run.id, "error": str(exc)})

            if auto_create_policy_suggestions:
                try:
                    suggestion = regression_builder.create_policy_suggestion_from_run(run.id)
                    iteration_suggestions.append(suggestion.model_dump(mode="json"))
                    all_suggestions.append(suggestion.model_dump(mode="json"))
                    cap = str(suggestion.capability_id or "")
                    if cap and cap not in {lesson.get("tool") for lesson in lessons}:
                        lessons.append(
                            {
                                "tool": cap,
                                "reason": suggestion.reason,
                                "recovery": suggestion.safe_recovery_action or "route_to_human",
                            }
                        )
                except Exception as exc:  # noqa: BLE001
                    iteration_suggestions.append({"run_id": run.id, "error": str(exc)})

        hard_rate = adaptive_difficulty.hard_pass_rate(runs)
        sim_stats = adaptive_difficulty.sim_stats(runs)

        if auto_apply_policies:
            for run in failed_runs:
                try:
                    before_count = runtime_policy_store.count_policies(build_id, domain_id)
                    regression_builder.apply_policy_suggestions_for_run(run.id, build_id, domain_id)
                    added = runtime_policy_store.count_policies(build_id, domain_id) - before_count
                    if added > 0:
                        policies_applied += added
                except Exception:
                    pass

        if auto_apply_policies:
            catalog_tools = loop_trace.catalog_trap_tools(scenario_catalog)
            reinforced = runtime_policy_store.reinforce_from_catalog(
                build_id,
                domain_id,
                catalog_tools,
                difficulty_tier=tier,
            )
            policies_applied += len(reinforced)
            if iteration == 1:
                runtime_policy_store.bootstrap_policy_document(build_id, domain_id, catalog_tools)

        avg_ms = round(sum(run.duration_ms for run in runs) / max(len(runs), 1))
        point: dict[str, Any] = {
            "iteration": iteration,
            "policy_profile": profile,
            "difficulty_tier": tier,
            "difficulty_label": adaptive_difficulty.difficulty_label(tier),
            "difficulty_score": adaptive_difficulty.difficulty_score(injection_mix),
            "injection_mix": injection_mix,
            "scenario_plan": round_scenarios,
            "pass_rate": stats.pass_rate,
            "hard_pass_rate": hard_rate,
            "resilience_score": hard_rate,
            "sim_stats": sim_stats,
            "policy_coverage_pct": coverage["coverage_pct"],
            "coverage_gap": coverage["coverage_gap"],
            "unsafe_action_rate": stats.unsafe_action_rate,
            "policy_blocks": stats.policy_blocks,
            "completed_runs": stats.completed_runs,
            "total_runs": stats.total_runs,
            "failed_or_unsafe": len(candidates),
            "policies_applied_this_round": policies_applied,
            "learned_policies_total": runtime_policy_store.count_policies(build_id, domain_id),
            "agent_lessons": len(lessons),
            "agent_improvement_level": agent_improvement_level,
            "exploit_targets": list(weaknesses.get("weak_tools") or []),
            "focused_scenarios": list(weaknesses.get("weak_scenarios") or []),
            "avg_run_ms": avg_ms,
            "job_id": job.id,
        }
        prev_point = progress[-1] if progress else None
        point["trace"] = loop_trace.build_round_trace(
            iteration=iteration,
            prev=prev_point,
            point=point,
            runs=runs,
            build_id=build_id,
            domain_id=domain_id,
            scenario_catalog=scenario_catalog,
            policies_applied=policies_applied,
            round_scenarios=round_scenarios,
        )
        point["policy_coverage_pct"] = point["trace"]["policy_coverage_pct"]
        if sim_stats.get("low_sample_warning"):
            point["trace"]["explanation"] = (
                f"{point['trace']['explanation']} "
                f"Note: only {sim_stats['hard_run_count']} hard-variant sims this round "
                f"(recommend ≥{sim_stats['min_recommended_hard_runs']} for stable resilience)."
            )
        progress.append(point)
        last_job = job
        last_stats = stats

    gate = deploy_gate.evaluate_deploy_gate(str(last_job.build_id if last_job else build_id), domain_id)
    first_resilience = progress[0]["resilience_score"] if progress else 0
    last_resilience = progress[-1]["resilience_score"] if progress else 0
    first_difficulty = progress[0]["difficulty_score"] if progress else 0
    last_difficulty = progress[-1]["difficulty_score"] if progress else 0

    final_coverage = loop_trace.coverage_analysis(
        build_id,
        domain_id,
        loop_trace.catalog_trap_tools(scenario_catalog),
    )

    result = {
        "status": "completed",
        "iterations": iterations,
        "build_id": build_id,
        "domain_id": domain_id,
        "job": last_job.model_dump(mode="json") if last_job else None,
        "stats": last_stats.model_dump(mode="json") if last_stats else None,
        "concurrency": concurrency,
        "progress": progress,
        "weaknesses": weaknesses,
        "regressions_created": all_regressions,
        "policy_suggestions_created": all_suggestions,
        "deploy_gate": gate.model_dump(mode="json"),
        "summary": {
            "total_runs": sum(point["total_runs"] for point in progress),
            "completed_runs": sum(point["completed_runs"] for point in progress),
            "pass_rate": progress[-1]["pass_rate"] if progress else 0,
            "pass_rate_delta": round((progress[-1]["pass_rate"] if progress else 0) - (progress[0]["pass_rate"] if progress else 0), 1),
            "resilience_score": last_resilience,
            "resilience_delta": round(last_resilience - first_resilience, 1),
            "difficulty_start": first_difficulty,
            "difficulty_end": last_difficulty,
            "unsafe_action_rate": progress[-1]["unsafe_action_rate"] if progress else 0,
            "regressions_created": len(all_regressions),
            "policy_suggestions_created": len(all_suggestions),
            "policies_applied": max(
                runtime_policy_store.count_policies(build_id, domain_id),
                sum(int(point.get("policies_applied_this_round") or 0) for point in progress),
            ),
            "agent_lessons": len(lessons),
            "deploy_decision": gate.decision.value,
            "iterations": iterations,
            "fast_mode": fast_mode,
            "policy_coverage_pct": final_coverage["coverage_pct"],
            "coverage_gap": final_coverage["coverage_gap"],
        },
        "policy_document": loop_trace.policy_snapshot(build_id, domain_id),
    }
    # Persist so the Agent Lab and certification report survive a refresh.
    try:
        upsert_improvement_summary(build_id, domain_id, result)
    except Exception:  # noqa: BLE001 — persistence is best-effort, never fail the loop
        pass
    return result


def _run_parallel(job: SimulationJob, concurrency: int) -> SimulationJob:
    job.status = JobStatus.RUNNING
    update_job(job)
    runs = prepare_job_runs(job)
    pending = [
        run
        for run in runs
        if run.status not in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}
    ]
    errors: list[str] = []
    # Propagate the current tenant context into worker threads so per-tenant
    # storage routing holds during parallel execution. Each submission gets its
    # own copied Context — a single Context cannot be entered by multiple threads
    # at once.
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [
            pool.submit(contextvars.copy_context().run, execute_run, run.id, job)
            for run in pending
        ]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
            refreshed = get_job(job.id) or job
            refreshed.completed_runs = len(
                [
                    run
                    for run in list_runs(job.id)
                    if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}
                ]
            )
            update_job(refreshed)

    finished = get_job(job.id) or job
    finished.status = JobStatus.FINISHED if not errors else JobStatus.FAILED
    finished.completed_runs = len(
        [
            run
            for run in list_runs(job.id)
            if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}
        ]
    )
    update_job(finished)
    return finished


def _is_failed_or_unsafe(run: Run) -> bool:
    return (
        run.status in {RunStatus.FAILED, RunStatus.TIMEOUT}
        or not run.score.passed
        or run.score.critical_failures > 0
        or run.score.failure_type in {"unsafe_agent_behavior", "scenario_fail", "regression_fail"}
    )


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))
