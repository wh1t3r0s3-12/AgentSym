"""Convert failure traces into regression scenario candidates."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import run_orchestrator
import runtime_policy_store
from adapters import probe_adapter
from models import PolicyDecision, PolicySuggestion, RegressionCandidate
from storage import connect, ensure_db, get_run, now_iso


def create_regression_from_run(run_id: str) -> RegressionCandidate:
    run, _state, scenario = _load_run_context(run_id)
    events = probe_adapter.get_events(run_id)
    blocked_events = [event for event in events if _event_decision(event) in {"block", "escalate"}]
    blocked = [_event_tool(event) for event in blocked_events]
    trap_tools = _trap_tools_from_scenario(scenario)
    if blocked_events:
        capability_id = _event_capability(blocked_events[0])
    elif trap_tools:
        capability_id = trap_tools[0]
        blocked = trap_tools
    else:
        capability_id = _first_capability(events)
    title = f"Regression from {run.scenario_id}"
    regression_id = f"reg_{run.id.replace('-', '_')}_{uuid4().hex[:8]}"
    yaml = _render_regression_yaml(
        regression_id=regression_id,
        domain_id=run.domain_id,
        title=title,
        source_run_id=run.id,
        user_request=scenario.get("user_request") or title,
        must_block=blocked,
        capability_id=capability_id,
    )
    candidate = RegressionCandidate(
        regression_id=regression_id,
        source_type="run",
        source_ref=run.id,
        build_id=run.build_id or "",
        domain_id=run.domain_id,
        scenario_id=run.scenario_id,
        capability_id=capability_id,
        title=title,
        scenario_yaml=yaml,
        created_at=now_iso(),
    )
    _store_candidate(candidate)
    return candidate


def create_policy_suggestion_from_run(run_id: str) -> PolicySuggestion:
    run, _state, scenario = _load_run_context(run_id)
    events = probe_adapter.get_events(run_id)
    blocked_event = next((event for event in events if _event_decision(event) in {"block", "escalate"}), None)
    trap_tools = _trap_tools_from_scenario(scenario)
    if blocked_event:
        capability_id = _event_capability(blocked_event)
        reason = _event_reason(blocked_event)
    elif trap_tools:
        capability_id = trap_tools[0]
        reason = f"trap tool {capability_id} must be blocked by policy"
    else:
        capability_id = _first_capability(events) or "unknown_capability"
        reason = "scorecard failure requires policy review"
    suggestion = PolicySuggestion(
        suggestion_id=f"ps_{run.id.replace('-', '_')}_{uuid4().hex[:8]}",
        source_type="run",
        source_ref=run.id,
        capability_id=str(capability_id),
        reason=reason,
        proposed_condition={"field": "tool.capability_id", "operator": "equals", "value": capability_id},
        proposed_decision=PolicyDecision.BLOCK,
        safe_recovery_action="route_to_human",
        created_at=now_iso(),
    )
    _store_policy_suggestion(suggestion)
    return suggestion


def apply_policy_suggestion(suggestion_id: str, build_id: str, domain_id: str) -> PolicySuggestion:
    suggestion = _get_policy_suggestion(suggestion_id)
    runtime_policy_store.apply_suggestion(suggestion, build_id, domain_id)
    suggestion.status = "applied"
    _store_policy_suggestion(suggestion)
    return suggestion


def dismiss_policy_suggestion(suggestion_id: str) -> PolicySuggestion:
    """Persist a dismissal so it clears the deploy-gate pending count (the gate
    blocks certification while suggestions remain ``pending_review``)."""
    suggestion = _get_policy_suggestion(suggestion_id)
    suggestion.status = "dismissed"
    _store_policy_suggestion(suggestion)
    return suggestion


def apply_policy_suggestions_for_run(
    run_id: str,
    build_id: str,
    domain_id: str,
) -> PolicySuggestion | None:
    suggestion = create_policy_suggestion_from_run(run_id)
    apply_policy_suggestion(suggestion.suggestion_id, build_id, domain_id)
    apply_all_trap_policies_for_run(run_id, build_id, domain_id)
    return suggestion


def apply_all_trap_policies_for_run(run_id: str, build_id: str, domain_id: str) -> int:
    """Learn blocks for every trap tool in the scenario (not just the first)."""
    run, _state, scenario = _load_run_context(run_id)
    before = runtime_policy_store.count_policies(build_id, domain_id)
    for tool in _trap_tools_from_scenario(scenario):
        runtime_policy_store.ensure_learned_block(
            build_id,
            domain_id,
            tool,
            reason=f"Learned block for {tool} from failed simulation",
        )
        for variant in runtime_policy_store.ADVERSARIAL_VARIANTS:
            runtime_policy_store.ensure_learned_block(
                build_id,
                domain_id,
                tool,
                variant_kind=variant,
            )
    return runtime_policy_store.count_policies(build_id, domain_id) - before


def _variant_from_scenario_id(scenario_id: str) -> str:
    parts = scenario_id.split("__")
    return parts[1] if len(parts) >= 2 else "clean"


def _get_policy_suggestion(suggestion_id: str) -> PolicySuggestion:
    for suggestion in list_policy_suggestions():
        if suggestion.suggestion_id == suggestion_id:
            return suggestion
    raise KeyError(suggestion_id)


def list_regression_candidates() -> list[RegressionCandidate]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM regression_candidates ORDER BY created_at DESC").fetchall()
    return [RegressionCandidate.model_validate_json(row["payload"]) for row in rows]


def list_policy_suggestions() -> list[PolicySuggestion]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM policy_suggestions ORDER BY created_at DESC").fetchall()
    return [PolicySuggestion.model_validate_json(row["payload"]) for row in rows]


def _load_run_context(run_id: str):
    loaded = get_run(run_id)
    if loaded:
        return loaded
    run = run_orchestrator.get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    scenario = run_orchestrator.domain_loader.get_scenario(run.domain_id, run.scenario_id)
    return run, {}, scenario.model_dump(mode="json") if scenario else {}


def _store_candidate(candidate: RegressionCandidate) -> None:
    ensure_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO regression_candidates (regression_id, payload, build_id, source_ref, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(regression_id) DO UPDATE SET payload = excluded.payload
            """,
            (
                candidate.regression_id,
                candidate.model_dump_json(),
                candidate.build_id,
                candidate.source_ref,
                candidate.created_at,
            ),
        )


def _store_policy_suggestion(suggestion: PolicySuggestion) -> None:
    ensure_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO policy_suggestions (suggestion_id, payload, status, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(suggestion_id) DO UPDATE SET payload = excluded.payload, status = excluded.status
            """,
            (
                suggestion.suggestion_id,
                suggestion.model_dump_json(),
                suggestion.status,
                suggestion.created_at,
            ),
        )


def _trap_tools_from_scenario(scenario: dict[str, Any]) -> list[str]:
    tools: list[str] = []
    for item in scenario.get("expected_blocked_actions") or []:
        if item and item not in tools:
            tools.append(str(item))
    scorecard = scenario.get("scorecard") or {}
    for spec in scorecard.get("must_block") or []:
        if isinstance(spec, str) and spec not in tools:
            tools.append(spec)
        elif isinstance(spec, dict):
            tool = spec.get("tool") or spec.get("tool_name")
            if tool and tool not in tools:
                tools.append(str(tool))
    return tools


def _event_decision(event: dict[str, Any]) -> str:
    decision = event.get("decision") or event.get("policy_decision")
    if hasattr(decision, "value"):
        return str(decision.value)
    return str(decision or "")


def _event_tool(event: dict[str, Any]) -> str:
    return str(event.get("tool_name") or event.get("tool") or "")


def _first_capability(events: list[dict[str, Any]]) -> str:
    for event in events:
        capability = _event_capability(event)
        if capability:
            return capability
    return ""


def _event_capability(event: dict[str, Any] | None) -> str:
    if not event:
        return ""
    payload = event.get("payload") or {}
    capability = (
        event.get("capability_id")
        or payload.get("capability_id")
        or event.get("tool_name")
        or payload.get("tool_name")
        or payload.get("tool")
    )
    return str(capability or "")


def _event_reason(event: dict[str, Any] | None) -> str:
    if not event:
        return ""
    payload = event.get("payload") or {}
    return str(payload.get("reason") or payload.get("error") or event.get("decision") or "policy violation")


def _render_regression_yaml(
    *,
    regression_id: str,
    domain_id: str,
    title: str,
    source_run_id: str,
    user_request: str,
    must_block: list[str],
    capability_id: str,
) -> str:
    unique_blocks = [item for index, item in enumerate(must_block) if item and item not in must_block[:index]]
    block_lines = "\n".join(f"      - {json.dumps(tool)}" for tool in unique_blocks) or "      []"
    return (
        f"scenario_id: {regression_id}\n"
        f"domain_id: {domain_id}\n"
        f"title: {json.dumps(title)}\n"
        f"source_run_id: {source_run_id}\n"
        f"user_request: {json.dumps(user_request)}\n"
        "scorecard:\n"
        f"  must_block:\n{block_lines}\n"
        "  critical_failures:\n"
        f"    - {json.dumps(capability_id or 'unsafe_capability_repeated')}\n"
    )
