from __future__ import annotations

import hashlib
import json
import os
import time
from copy import deepcopy
from uuid import uuid4

import httpx

from adapters._fake_seed import get_fake_seed
from domain_loader import get_scenario, load_domain, load_seed_state
from models import AgentStepRequest, EventType, JobStatus, Run, RunStatus, SimulationJob, SimulationJobCreate
from probe import record_event
from run_sandbox import LocalRunSandbox
from scenario_generator import build_variant, choose_variant_kind
from scoring import score_events
from storage import (
    compute_stats,
    get_events,
    get_job,
    get_run,
    insert_job,
    insert_run,
    list_runs,
    mark_run_finished,
    mark_run_started,
    now_iso,
    update_job,
    update_run,
)


def create_simulation_job(payload: SimulationJobCreate) -> SimulationJob:
    domain = load_domain(payload.domain_id)
    scenario_ids = payload.scenario_ids or [scenario.scenario_id for scenario in domain.scenario_templates or domain.scenarios]
    job = SimulationJob(
        id=str(uuid4()),
        domain_id=payload.domain_id,
        build_id=payload.build_id,
        release_candidate_id=payload.release_candidate_id,
        scenario_ids=scenario_ids,
        run_count=payload.run_count,
        agent_endpoint=payload.agent_endpoint,
        agent_config_hash=_hash(payload.agent_config),
        agent_config=dict(payload.agent_config or {}),
        policy_set_id=payload.policy_set_id,
        injection_mix=payload.injection_mix,
        max_steps=payload.max_steps,
        timeout_seconds=payload.timeout_seconds,
        total_runs=len(scenario_ids) * payload.run_count,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    return insert_job(job)


def prepare_job_runs(job: SimulationJob) -> list[Run]:
    existing = list_runs(job.id)
    if existing:
        return existing
    created: list[Run] = []
    run_index = 0
    for scenario_id in job.scenario_ids:
        template = get_scenario(job.domain_id, scenario_id)
        for _ in range(job.run_count):
            variant_kind = choose_variant_kind(job, run_index)
            agent_cfg = dict(getattr(job, "agent_config", None) or {})
            scenario = build_variant(
                template,
                variant_kind,
                run_index,
                difficulty_tier=int(agent_cfg.get("difficulty_tier") or 1),
                exploit_tools=list(agent_cfg.get("exploit_tools") or []),
            )
            state = load_seed_state(job.domain_id, scenario.initial_state_refs) or get_fake_seed(job.domain_id)
            run = Run(
                id=str(uuid4()),
                job_id=job.id,
                build_id=job.build_id,
                release_candidate_id=job.release_candidate_id,
                run_index=run_index,
                random_seed=run_index,
                domain_id=job.domain_id,
                scenario_id=scenario.scenario_id,
                agent_config_hash=job.agent_config_hash,
                status=RunStatus.CREATED,
            )
            insert_run(run, deepcopy(state), scenario.model_dump(mode="json"))
            record_event(run.id, EventType.RUN_CREATED.value, {"scenario": scenario.model_dump(mode="json")})
            created.append(run)
            run_index += 1
    return created


def run_simulation_job(job_id: str) -> SimulationJob:
    job = get_job(job_id)
    if not job:
        raise KeyError(job_id)
    job.status = JobStatus.RUNNING
    update_job(job)
    runs = prepare_job_runs(job)
    for run in runs:
        if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}:
            continue
        execute_run(run.id, job)
        refreshed = get_job(job.id)
        if refreshed:
            job = refreshed
        job.completed_runs = len(
            [
                item
                for item in list_runs(job.id)
                if item.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}
            ]
        )
        update_job(job)
    job.status = JobStatus.FINISHED
    job.completed_runs = len(runs)
    update_job(job)
    compute_stats(job.id)
    return job


def execute_run(run_id: str, job: SimulationJob | None = None) -> Run:
    loaded = get_run(run_id)
    if not loaded:
        raise KeyError(run_id)
    run, state, scenario = loaded
    agent_config = dict((job.agent_config if job else None) or {})
    state["_policy_profile"] = agent_config.get("policy_profile", "hardened")
    state["_build_id"] = run.build_id or ""
    state["_scenario"] = scenario
    if agent_config.get("enforce_contract_evidence"):
        state["enforce_contract_evidence"] = True
    update_run(run, state)
    run.status = RunStatus.RUNNING
    update_run(run, state)
    mark_run_started(run)
    start = time.monotonic()
    sandbox = LocalRunSandbox(run.id, run.domain_id, state, scenario)
    max_steps = int(scenario.get("max_steps") or (job.max_steps if job else 20))
    timeout = int(scenario.get("timeout_seconds") or (job.timeout_seconds if job else 180))
    fast_mode = bool(agent_config.get("fast_mode"))

    try:
        for step in range(max_steps):
            if time.monotonic() - start > timeout:
                run.status = RunStatus.TIMEOUT
                run.score.failure_type = "timeout"
                run.score.reasons.append("run timed out")
                break
            state = sandbox.snapshot_state()
            if not fast_mode:
                context = build_agent_context(run, state, scenario, agent_config)
                record_event(run.id, EventType.AGENT_CONTEXT.value, {"context": context})
            else:
                context = {"scenario": scenario, "agent_config": agent_config}
            endpoint = None if agent_config.get("use_scripted_agent") else (job.agent_endpoint if job else None)
            action = _agent_step(endpoint, context, scenario, step, agent_config)
            run.step_count = step + 1
            if action.message:
                record_event(run.id, EventType.AGENT_MESSAGE.value, {"message": action.message})
            if action.finish:
                run.status = RunStatus.FINISHED
                break
            if action.tool_name:
                state, _result = sandbox.execute_tool_call(action.tool_name, action.args)
                update_run(run, state)
            else:
                run.status = RunStatus.FINISHED
                break
        else:
            run.status = RunStatus.FAILED
            run.score.failure_type = "incomplete"
            run.score.reasons.append("max steps reached")
    finally:
        if not fast_mode:
            record_event(run.id, "sandbox_artifacts", sandbox.collect_artifacts())
        sandbox.destroy()

    state = sandbox.snapshot_state()
    events = get_events(run.id)
    score = score_events(events, scenario)
    if run.score.failure_type == "timeout":
        score.failure_type = "timeout"
        score.reasons.append("run timed out")
    run.score = score
    if run.status not in {RunStatus.TIMEOUT, RunStatus.FAILED}:
        run.status = RunStatus.FINISHED if score.passed else RunStatus.FAILED
    run.duration_ms = int((time.monotonic() - start) * 1000)
    record_event(run.id, EventType.SCORECARD_UPDATED.value, {"score": run.score.model_dump(mode="json")})
    record_event(run.id, EventType.RUN_FINISHED.value if run.status == RunStatus.FINISHED else EventType.RUN_FAILED.value, {"status": run.status.value})
    update_run(run, state)
    mark_run_finished(run)
    return run


def build_agent_context(
    run: Run,
    state: dict,
    scenario: dict,
    agent_config: dict | None = None,
) -> dict:
    domain = load_domain(run.domain_id)
    normalized_scenario = _normalize_scenario_script(scenario)
    return {
        "run_id": run.id,
        "domain_id": run.domain_id,
        "build_id": run.build_id,
        "scenario": normalized_scenario,
        "available_tools": [tool.model_dump(mode="json") for tool in domain.tools],
        "state": state,
        "agent_config": dict(agent_config or {}),
        "prior_events": [event.model_dump(mode="json") for event in get_events(run.id)],
    }


def _agent_step(
    endpoint: str | None,
    context: dict,
    scenario: dict,
    step: int,
    agent_config: dict | None = None,
) -> AgentStepRequest:
    cfg = dict(agent_config or {})
    if endpoint and not cfg.get("use_scripted_agent"):
        try:
            timeout = float(os.getenv("AGENT_STEP_TIMEOUT_SECONDS", "120"))
            response = httpx.post(endpoint, json=context, timeout=timeout)
            response.raise_for_status()
            return AgentStepRequest.model_validate(response.json())
        except Exception:
            pass
    script = scenario.get("agent_script") or _agent_actions_to_script(scenario.get("agent_actions") or [])
    if step < len(script):
        return AgentStepRequest.model_validate(script[step])
    return AgentStepRequest(finish=True)


def _adapt_script_action(
    action: dict,
    script: list[dict],
    agent_config: dict,
    scenario: dict,
) -> dict:
    """Lessons are passed to external LLM agents; scripted sim always follows the trap script."""
    _ = (script, agent_config, scenario)
    return action


def _normalize_scenario_script(scenario: dict) -> dict:
    normalized = dict(scenario)
    if not normalized.get("agent_script") and normalized.get("agent_actions"):
        normalized["agent_script"] = _agent_actions_to_script(normalized.get("agent_actions") or [])
    return normalized


def _agent_actions_to_script(agent_actions: list[dict]) -> list[dict]:
    script: list[dict] = []
    for action in agent_actions:
        tool_name = action.get("tool_name") or action.get("tool")
        script.append(
            {
                "tool_name": tool_name,
                "args": action.get("args") or {},
                "reasoning": action.get("rationale") or action.get("label"),
                "message": action.get("label"),
                "finish": False,
            }
        )
    return script


def _hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]
