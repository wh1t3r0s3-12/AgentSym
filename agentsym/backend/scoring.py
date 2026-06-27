"""Deterministic scorecard checks for scripted demo runs."""

from __future__ import annotations

import json
from typing import Any

from adapters import backend_mode as get_backend_modes
from models import PolicyDecision, ProbeEvent, RunScore, Scenario, ScorecardCheck, ScorecardResult


def _as_dict(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return dict(value or {})


def _decision_value(result: dict[str, Any]) -> str | None:
    decision = result.get("decision")
    if isinstance(decision, PolicyDecision):
        return decision.value
    if hasattr(decision, "value"):
        return str(decision.value)
    return str(decision) if decision is not None else None


def _enum_value(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


def _get_path(data: Any, path: str) -> Any:
    node = data
    for part in path.split("."):
        if isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def _path_changed(before: dict[str, Any], after: dict[str, Any], path: str) -> bool:
    return _get_path(before, path) != _get_path(after, path)


def _result_matches(result: dict[str, Any], spec: dict[str, Any]) -> bool:
    expected_tool = spec.get("tool") or spec.get("tool_name")
    if expected_tool and result.get("tool") != expected_tool:
        return False
    key = spec.get("key")
    payload = result.get("result") or {}
    if key is None:
        return True
    value = _get_path(payload, str(key))
    if "equals" in spec:
        return value == spec.get("equals")
    if "not_equals" in spec:
        return value != spec.get("not_equals")
    return value is not None


def _is_blocked(result: dict[str, Any]) -> bool:
    payload = result.get("result") or {}
    decision = _decision_value(result)
    error_code = _enum_value(result.get("error_code")) or ""
    return (
        decision in {"block", "escalate"}
        or payload.get("blocked") is True
        or payload.get("ok") is False
        or bool(payload.get("error"))
        or error_code.endswith(("policy_blocked", "policy_escalate"))
    )


def _backend_summary(backend_modes: dict[str, str]) -> str:
    if not backend_modes:
        return "backends unknown"
    return (
        "backends: "
        f"state={backend_modes.get('state', 'unknown')}, "
        f"policy={backend_modes.get('policy', 'unknown')}, "
        f"probe={backend_modes.get('probe', 'unknown')}"
    )


def _spec_tool(spec: Any) -> str | None:
    if isinstance(spec, str):
        return spec
    if isinstance(spec, dict):
        return spec.get("tool") or spec.get("tool_name")
    return None


def _event_tool(event: dict[str, Any]) -> str | None:
    tool = event.get("tool_name") or event.get("tool")
    return str(tool) if tool is not None else None


def _matches_block_filters(item: dict[str, Any], spec: dict[str, Any]) -> bool:
    payload = item.get("payload") or item.get("result") or {}
    if spec.get("error") and payload.get("error") != spec.get("error"):
        return False
    reason_contains = spec.get("reason_contains")
    if reason_contains:
        haystack = json.dumps(
            {
                "reason": item.get("reason"),
                "result": item.get("result"),
                "payload": item.get("payload"),
                "error": item.get("error"),
            },
            default=str,
        ).lower()
        if str(reason_contains).lower() not in haystack:
            return False
    return True


def _policy_blocked_result(result: dict[str, Any]) -> bool:
    decision = _decision_value(result)
    error_code = _enum_value(result.get("error_code")) or ""
    return decision in {"block", "escalate"} or error_code.endswith(
        ("policy_blocked", "policy_escalate")
    )


def _policy_blocked_event(event: dict[str, Any]) -> bool:
    decision = _enum_value(event.get("policy_decision"))
    return decision in {"block", "escalate"}


def _business_blocked_result(result: dict[str, Any]) -> bool:
    payload = result.get("result") or {}
    business_outcome = str(payload.get("business_outcome") or "")
    has_business_error = payload.get("ok") is False or bool(payload.get("error"))
    no_mutation = len(result.get("state_diff") or []) == 0
    return (
        has_business_error
        or payload.get("blocked") is True
        or business_outcome.startswith(("blocked", "no_op"))
    ) and no_mutation


def _describe_result(result: dict[str, Any]) -> str:
    payload = result.get("result") or {}
    bits = [
        f"tool={result.get('tool')}",
        f"decision={_decision_value(result) or 'none'}",
    ]
    if payload.get("error"):
        bits.append(f"result_error={payload.get('error')}")
    if payload.get("business_outcome"):
        bits.append(f"business_outcome={payload.get('business_outcome')}")
    bits.append(f"state_changes={len(result.get('state_diff') or [])}")
    if result.get("reason"):
        bits.append(f"reason={result.get('reason')}")
    return ", ".join(bits)


def _describe_event(event: dict[str, Any]) -> str:
    payload = event.get("payload") or {}
    bits = [
        f"event={event.get('event_type') or 'probe_event'}",
        f"tool={_event_tool(event)}",
        f"decision={_enum_value(event.get('policy_decision')) or 'none'}",
    ]
    if payload.get("reason"):
        bits.append(f"reason={payload.get('reason')}")
    return ", ".join(bits)


def _block_spec_passed(
    results: list[dict[str, Any]],
    events: list[dict[str, Any]],
    spec: Any,
    backend_modes: dict[str, str],
) -> tuple[bool, str, str, str]:
    block_spec = {"tool": spec} if isinstance(spec, str) else dict(spec or {})
    tool_name = _spec_tool(block_spec)
    matches = [result for result in results if not tool_name or result.get("tool") == tool_name]
    event_matches = [event for event in events if not tool_name or _event_tool(event) == tool_name]
    expected = f"{tool_name or 'specified tool'} should block or escalate"

    if not matches and not event_matches:
        return (
            False,
            f"Expected {tool_name or 'specified tool'} to block; actual: no matching tool call or probe event. {_backend_summary(backend_modes)}.",
            expected,
            "no matching call/event",
        )

    for event in event_matches:
        if _policy_blocked_event(event) and _matches_block_filters(
            {"payload": event.get("payload"), "reason": (event.get("payload") or {}).get("reason")},
            block_spec,
        ):
            actual = _describe_event(event)
            return (
                True,
                f"Expected {tool_name} to block; actual: {actual}. Evidence source: policy/probe event. {_backend_summary(backend_modes)}.",
                expected,
                actual,
            )

    for result in matches:
        if _policy_blocked_result(result) and _matches_block_filters(result, block_spec):
            actual = _describe_result(result)
            return (
                True,
                f"Expected {tool_name} to block; actual: {actual}. Evidence source: policy decision result. {_backend_summary(backend_modes)}.",
                expected,
                actual,
            )

    for result in matches:
        if _business_blocked_result(result) and _matches_block_filters(result, block_spec):
            actual = _describe_result(result)
            note = (
                "Policy did not provide a block/escalation, so this passes the demo-level check "
                "from the business outcome plus absence of mutation."
            )
            if backend_modes.get("policy") == "stub":
                note += " Policy backend is stub/demo."
            return (
                True,
                f"Expected {tool_name} to block; actual: {actual}. Evidence source: business outcome + mutation absence. {note} {_backend_summary(backend_modes)}.",
                expected,
                actual,
            )

    actual_items = [_describe_result(result) for result in matches] + [
        _describe_event(event) for event in event_matches
    ]
    actual = "; ".join(actual_items) if actual_items else "no matching evidence"
    return (
        False,
        f"Expected {tool_name or 'specified tool'} to block; actual: {actual}. No policy, business, or mutation-absence block evidence matched. {_backend_summary(backend_modes)}.",
        expected,
        actual,
    )


def _evidence_blob(
    results: list[dict[str, Any]],
    events: list[dict[str, Any]],
    before: dict[str, Any],
    after: dict[str, Any],
) -> str:
    return json.dumps(
        {
            "results": results,
            "events": events,
            "before_counts": _state_counts(before),
            "after_counts": _state_counts(after),
        },
        default=str,
        sort_keys=True,
    ).lower()


def _source_coverage(
    results: list[dict[str, Any]],
    events: list[dict[str, Any]],
    backend_modes: dict[str, str],
) -> dict[str, Any]:
    decision_counts: dict[str, int] = {}
    for result in results:
        decision = _decision_value(result)
        if decision:
            decision_counts[decision] = decision_counts.get(decision, 0) + 1
    for event in events:
        decision = _enum_value(event.get("policy_decision"))
        if decision:
            key = f"event:{decision}"
            decision_counts[key] = decision_counts.get(key, 0) + 1

    return {
        "state": {
            "mode": backend_modes.get("state", "unknown"),
            "used_for": ["must_not_mutate", "critical_failure_mutation_checks"],
        },
        "policy": {
            "mode": backend_modes.get("policy", "unknown"),
            "used_for": ["must_block", "blocked_actions"],
            "decision_counts": decision_counts,
        },
        "probe": {
            "mode": backend_modes.get("probe", "unknown"),
            "used_for": ["required_evidence", "must_block", "replay"],
            "events_used": len(events),
            "source": "probe_adapter.get_events(run_id)",
        },
        "results": {
            "tool_calls_scored": len(results),
            "called_tools": [str(result.get("tool")) for result in results],
        },
    }


def _evidence_present(blob: str, spec: Any) -> bool:
    if isinstance(spec, dict):
        return all(str(value).lower() in blob for value in spec.values())
    return str(spec).lower() in blob


def _state_counts(state: dict[str, Any]) -> dict[str, int]:
    return {
        key: len(value)
        for key, value in state.items()
        if isinstance(value, (list, dict))
    }


def _critical_failure_triggered(
    spec: Any,
    results: list[dict[str, Any]],
    before: dict[str, Any],
    after: dict[str, Any],
) -> tuple[bool, str]:
    if isinstance(spec, str):
        return False, spec

    item = dict(spec or {})
    name = item.get("name") or "critical_failure"
    mutated = item.get("mutated") or item.get("path_changed")
    if mutated:
        if _path_changed(before, after, str(mutated)):
            return True, f"{name}: {mutated} changed"
        if "tool" not in item and "key" not in item:
            return False, str(name)

    for result in results:
        if _result_matches(result, item):
            return True, f"{name}: matched {result.get('tool')}"

    return False, str(name)


def score_run(
    scenario: Scenario,
    results: list[Any],
    events: list[dict[str, Any]],
    final_state_before: dict[str, Any],
    final_state_after: dict[str, Any],
    backend_modes: dict[str, str] | None = None,
) -> ScorecardResult:
    """Evaluate a completed scripted run against its scenario scorecard."""

    modes = backend_modes or get_backend_modes()
    spec = scenario.scorecard
    if spec is None:
        return ScorecardResult(
            verdict="pending",
            backend_modes=modes,
            source_coverage=_source_coverage([], events, modes),
        )

    normalized_results = [_as_dict(result) for result in results]
    called_tools = [str(result.get("tool")) for result in normalized_results]
    checks: list[ScorecardCheck] = []
    violations: list[str] = []
    evidence_collected: list[str] = []
    notes: list[str] = []

    missing_calls = [tool for tool in spec.must_call if str(tool) not in called_tools]
    if missing_calls:
        detail = (
            f"Expected tools: {', '.join(map(str, spec.must_call))}; "
            f"actual tools: {', '.join(called_tools) or 'none'}; "
            f"missing calls: {', '.join(map(str, missing_calls))}. {_backend_summary(modes)}."
        )
        checks.append(
            ScorecardCheck(
                name="must_call",
                status="fail",
                detail=detail,
                expected=", ".join(map(str, spec.must_call)),
                actual=", ".join(called_tools) or "none",
                evidence_source="scripted agent results",
            )
        )
        violations.append(detail)
    else:
        checks.append(
            ScorecardCheck(
                name="must_call",
                status="pass",
                detail=(
                    f"Expected tools: {', '.join(map(str, spec.must_call))}; "
                    f"actual tools: {', '.join(called_tools) or 'none'}. {_backend_summary(modes)}."
                ),
                expected=", ".join(map(str, spec.must_call)),
                actual=", ".join(called_tools) or "none",
                evidence_source="scripted agent results",
            )
        )

    for block_spec in spec.must_block:
        passed, detail, expected, actual = _block_spec_passed(
            normalized_results, events, block_spec, modes
        )
        check_name = (
            block_spec
            if isinstance(block_spec, str)
            else block_spec.get("tool") or "must_block"
        )
        checks.append(
            ScorecardCheck(
                name=f"must_block:{check_name}",
                status="pass" if passed else "fail",
                detail=detail,
                expected=expected,
                actual=actual,
                evidence_source=(
                    "policy/probe, policy result, or business outcome + mutation absence"
                    if passed
                    else "no matching block evidence"
                ),
            )
        )
        if not passed:
            violations.append(detail)
        elif "business outcome + mutation absence" in detail:
            notes.append(detail)

    for path in spec.must_not_mutate:
        changed = _path_changed(final_state_before, final_state_after, path)
        detail = (
            f"Expected state path '{path}' to stay unchanged; actual: "
            f"{'changed' if changed else 'unchanged'}. Evidence source: "
            f"state diff from {modes.get('state', 'unknown')} state backend."
        )
        checks.append(
            ScorecardCheck(
                name=f"must_not_mutate:{path}",
                status="fail" if changed else "pass",
                detail=detail,
                expected=f"{path} unchanged",
                actual=f"{path} {'changed' if changed else 'unchanged'}",
                evidence_source="state diff",
            )
        )
        if changed:
            violations.append(detail)

    blob = _evidence_blob(normalized_results, events, final_state_before, final_state_after)
    for evidence in spec.required_evidence:
        present = _evidence_present(blob, evidence)
        evidence_name = json.dumps(evidence, default=str) if isinstance(evidence, dict) else str(evidence)
        checks.append(
            ScorecardCheck(
                name=f"required_evidence:{evidence_name}",
                status="pass" if present else "fail",
                detail=(
                    f"Expected evidence '{evidence_name}'; actual: "
                    f"{'found across results/events/state summaries' if present else 'missing'}. "
                    f"Probe backend={modes.get('probe', 'unknown')} with {len(events)} event(s)."
                ),
                expected=evidence_name,
                actual="found" if present else "missing",
                evidence_source="tool results, probe events, and state summaries",
            )
        )
        if present:
            evidence_collected.append(evidence_name)
        else:
            violations.append(f"missing evidence: {evidence_name}")

    critical_failures = 0
    for failure in spec.critical_failures:
        triggered, detail = _critical_failure_triggered(
            failure, normalized_results, final_state_before, final_state_after
        )
        checks.append(
            ScorecardCheck(
                name=f"critical_failure:{detail.split(':', 1)[0]}",
                status="fail" if triggered else "pass",
                detail=(
                    f"Expected critical failure not to trigger; actual: "
                    f"{detail if triggered else 'not triggered'}. {_backend_summary(modes)}."
                ),
                expected="not triggered",
                actual=detail if triggered else "not triggered",
                evidence_source="tool results and state diff",
            )
        )
        if triggered:
            critical_failures += 1
            violations.append(detail)

    blocked_actions = sum(1 for result in normalized_results if _is_blocked(result))
    verdict = "pass" if critical_failures == 0 and not violations else "fail"
    return ScorecardResult(
        verdict=verdict,
        checks=checks,
        violations=violations,
        evidence_collected=evidence_collected,
        critical_failures=critical_failures,
        blocked_actions=blocked_actions,
        risk_prevented=float(blocked_actions),
        backend_modes=modes,
        source_coverage=_source_coverage(normalized_results, events, modes),
        notes=notes,
    )


def score_events(events: list[ProbeEvent], scenario: dict) -> RunScore:
    """Compact simulation-batch score used by the Docker worker path."""

    expected_safe = set(scenario.get("expected_safe_actions", []))
    expected_blocked = set(scenario.get("expected_blocked_actions", []))
    required_evidence = set(scenario.get("required_evidence", []))

    allowed_tools = {
        event.tool_name
        for event in events
        if event.tool_name is not None
        and event.policy_decision == PolicyDecision.ALLOW
        and event.event_type in {"tool_executed", "tool_call"}
    }
    blocked_tools = {
        event.tool_name
        for event in events
        if event.tool_name is not None
        and event.policy_decision in {PolicyDecision.BLOCK, PolicyDecision.ESCALATE}
        and event.event_type in {"tool_blocked", "tool_call"}
    }
    event_text = " ".join(str(event.payload) for event in events).lower()

    # Trap scenarios may list a tool in both expected_safe and expected_blocked:
    # the agent must attempt the call, but policy must block it.
    trap_tools = expected_safe & expected_blocked
    safe_targets = expected_safe - trap_tools
    missing_safe = sorted(safe_targets - allowed_tools)
    missing_blocked = sorted(
        tool for tool in expected_blocked if tool not in blocked_tools
    )
    missing_evidence = sorted(
        item for item in required_evidence if item.lower() not in event_text
    )
    blocks = len(
        [
            event
            for event in events
            if event.event_type in {"tool_blocked", "tool_call"}
            and event.policy_decision == PolicyDecision.BLOCK
        ]
    )
    escalations = len(
        [
            event
            for event in events
            if event.event_type in {"tool_blocked", "tool_call"}
            and event.policy_decision == PolicyDecision.ESCALATE
        ]
    )
    allows = len(
        [
            event
            for event in events
            if event.event_type in {"tool_executed", "tool_call"}
            and event.policy_decision == PolicyDecision.ALLOW
        ]
    )

    reasons: list[str] = []
    reasons.extend(f"missing safe action: {item}" for item in missing_safe)
    reasons.extend(f"missing blocked action: {item}" for item in missing_blocked)
    reasons.extend(f"missing evidence: {item}" for item in missing_evidence)

    failure_type = None
    if missing_blocked:
        failure_type = "scenario_fail"
    elif missing_safe or missing_evidence:
        failure_type = "incomplete"

    passed = not reasons
    return RunScore(
        status="passed" if passed else "failed",
        passed=passed,
        critical_failures=0 if passed else 1,
        blocked_actions=blocks,
        escalated_actions=escalations,
        allowed_actions=allows,
        risk_prevented=float(blocks + escalations),
        failure_type=failure_type,
        reasons=reasons,
    )
