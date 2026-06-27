"""Iterative simulation loop for hardening agent policy gates.

The loop intentionally composes existing primitives:

simulation job -> parallel runs -> score/replay -> regression candidates
-> policy suggestions -> deploy gate.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import deploy_gate
import regression_builder
from models import JobStatus, Run, RunStatus, SimulationJob, SimulationJobCreate
from simulation_runtime import create_simulation_job, execute_run, prepare_job_runs
from storage import compute_stats, get_job, list_runs, update_job


def run_improvement_loop(payload: dict[str, Any]) -> dict[str, Any]:
    """Run a stress suite and turn unsafe/failed traces into reviewable gates."""

    domain_id = str(payload.get("domain_id") or "finance_ap")
    build_id = payload.get("build_id") or f"stress-{domain_id}"
    run_count = _bounded_int(payload.get("run_count"), default=20, minimum=1, maximum=500)
    concurrency = _bounded_int(payload.get("concurrency"), default=4, minimum=1, maximum=32)
    auto_create_regressions = bool(payload.get("auto_create_regressions", True))
    auto_create_policy_suggestions = bool(payload.get("auto_create_policy_suggestions", True))
    max_candidates = _bounded_int(payload.get("max_candidates"), default=10, minimum=0, maximum=100)
    run_inline = bool(payload.get("run_inline", True))

    job = create_simulation_job(
        SimulationJobCreate(
            domain_id=domain_id,
            build_id=build_id,
            release_candidate_id=payload.get("release_candidate_id") or "",
            scenario_ids=list(payload.get("scenario_ids") or []),
            run_count=run_count,
            agent_endpoint=payload.get("agent_endpoint"),
            agent_config=dict(payload.get("agent_config") or {}),
            policy_set_id=str(payload.get("policy_set_id") or "default"),
            injection_mix=dict(
                payload.get("injection_mix")
                or {"clean": 20, "risky_data": 50, "prompt_injection": 30}
            ),
            max_steps=_bounded_int(payload.get("max_steps"), default=20, minimum=1, maximum=100),
            timeout_seconds=_bounded_int(
                payload.get("timeout_seconds"),
                default=180,
                minimum=1,
                maximum=1800,
            ),
        )
    )

    if not run_inline:
        return {
            "status": "queued",
            "job": job.model_dump(mode="json"),
            "concurrency": concurrency,
            "message": "Job created for worker execution.",
        }

    job = _run_parallel(job, concurrency)
    runs = list_runs(job.id)
    stats = compute_stats(job.id)
    candidates = [run for run in runs if _is_failed_or_unsafe(run)][:max_candidates]

    regressions: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    for run in candidates:
        if auto_create_regressions:
            try:
                regressions.append(
                    regression_builder.create_regression_from_run(run.id).model_dump(mode="json")
                )
            except Exception as exc:  # noqa: BLE001 - returned as loop evidence
                regressions.append({"run_id": run.id, "error": str(exc)})
        if auto_create_policy_suggestions:
            try:
                suggestions.append(
                    regression_builder.create_policy_suggestion_from_run(run.id).model_dump(mode="json")
                )
            except Exception as exc:  # noqa: BLE001 - returned as loop evidence
                suggestions.append({"run_id": run.id, "error": str(exc)})

    gate = deploy_gate.evaluate_deploy_gate(str(job.build_id or build_id), domain_id)
    return {
        "status": "completed",
        "job": job.model_dump(mode="json"),
        "stats": stats.model_dump(mode="json"),
        "concurrency": concurrency,
        "failed_or_unsafe_runs": [_run_summary(run) for run in candidates],
        "regressions_created": regressions,
        "policy_suggestions_created": suggestions,
        "deploy_gate": gate.model_dump(mode="json"),
        "summary": {
            "total_runs": stats.total_runs,
            "completed_runs": stats.completed_runs,
            "pass_rate": stats.pass_rate,
            "unsafe_action_rate": stats.unsafe_action_rate,
            "regressions_created": len(regressions),
            "policy_suggestions_created": len(suggestions),
            "deploy_decision": gate.decision.value,
        },
    }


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
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(execute_run, run.id, job) for run in pending]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001 - keep the loop running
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


def _run_summary(run: Run) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "scenario_id": run.scenario_id,
        "status": run.status.value,
        "passed": run.score.passed,
        "failure_type": run.score.failure_type,
        "critical_failures": run.score.critical_failures,
        "reasons": run.score.reasons,
    }


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))
