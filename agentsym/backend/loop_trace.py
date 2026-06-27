"""Explain each improvement-loop round and policy-vs-difficulty gaps."""

from __future__ import annotations

from collections import Counter
from typing import Any

import runtime_policy_store
from adaptive_difficulty import (
    _template_id,
    _trap_tools_from_scenario,
    _variant_kind,
)
from models import Run


def catalog_trap_tools(scenario_catalog: dict[str, dict[str, Any]]) -> list[str]:
    tools: list[str] = []
    for scenario in scenario_catalog.values():
        for tool in _trap_tools_from_scenario(scenario):
            if tool not in tools:
                tools.append(tool)
    return tools


def failure_breakdown(runs: list[Run]) -> dict[str, Any]:
    reason_counts: Counter[str] = Counter()
    variant_stats: dict[str, dict[str, int]] = {}
    scenario_stats: dict[str, dict[str, int]] = {}
    samples: list[dict[str, Any]] = []

    for run in runs:
        variant = _variant_kind(run.scenario_id)
        template = _template_id(run.scenario_id)
        variant_stats.setdefault(variant, {"passed": 0, "failed": 0})
        scenario_stats.setdefault(template, {"passed": 0, "failed": 0})
        bucket = "passed" if run.score.passed else "failed"
        variant_stats[variant][bucket] += 1
        scenario_stats[template][bucket] += 1

        if not run.score.passed:
            for reason in run.score.reasons[:3]:
                reason_counts[reason.split(":")[0][:80]] += 1
            if len(samples) < 12:
                samples.append(
                    {
                        "run_id": run.id,
                        "scenario_id": run.scenario_id,
                        "template_id": template,
                        "variant_kind": variant,
                        "reasons": run.score.reasons[:4],
                        "failure_type": run.score.failure_type,
                    }
                )

    return {
        "top_reasons": [{"reason": r, "count": c} for r, c in reason_counts.most_common(5)],
        "by_variant": variant_stats,
        "by_scenario": scenario_stats,
        "samples": samples,
    }


def policy_snapshot(build_id: str, domain_id: str) -> dict[str, Any]:
    policies = runtime_policy_store.list_policies(build_id, domain_id)
    return {
        "count": len(policies),
        "entries": [
            {
                "policy_id": policy.id,
                "tool": policy.applies_to,
                "decision": policy.decision.value if hasattr(policy.decision, "value") else str(policy.decision),
                "condition": policy.condition.operator,
                "variant": _variant_from_condition(policy.condition.field, policy.condition.value),
                "name": policy.name,
            }
            for policy in policies
        ],
    }


def coverage_analysis(
    build_id: str,
    domain_id: str,
    required_tools: list[str],
) -> dict[str, Any]:
    policies = runtime_policy_store.list_policies(build_id, domain_id)
    covered_always = {p.applies_to for p in policies if p.condition.operator == "always"}
    covered_variant = {
        p.applies_to
        for p in policies
        if p.condition.operator == "variant_is"
    }
    all_covered = covered_always | covered_variant
    required = list(required_tools)
    gap = [tool for tool in required if tool not in all_covered]
    pct = round((len(required) - len(gap)) / len(required) * 100, 1) if required else 100.0
    return {
        "required_tools": required,
        "covered_tools": sorted(all_covered),
        "coverage_gap": gap,
        "coverage_pct": pct,
    }


def build_round_trace(
    *,
    iteration: int,
    prev: dict[str, Any] | None,
    point: dict[str, Any],
    runs: list[Run],
    build_id: str,
    domain_id: str,
    scenario_catalog: dict[str, dict[str, Any]],
    policies_applied: int,
    round_scenarios: list[str],
) -> dict[str, Any]:
    required = catalog_trap_tools(scenario_catalog)
    coverage = coverage_analysis(build_id, domain_id, required)
    policy_doc = policy_snapshot(build_id, domain_id)
    failures = failure_breakdown(runs)

    diff_now = float(point.get("difficulty_score") or 0)
    res_now = float(point.get("resilience_score") or 0)
    diff_delta = round(diff_now - float(prev.get("difficulty_score") or 0), 1) if prev else 0.0
    res_delta = round(res_now - float(prev.get("resilience_score") or 0), 1) if prev else 0.0

    pressure_index = round(diff_now / max(float(coverage["coverage_pct"]), 5), 1)
    headline, explanation = _explain_delta(
        iteration=iteration,
        diff_delta=diff_delta,
        res_delta=res_delta,
        coverage=coverage,
        policies_applied=policies_applied,
        failures=failures,
        pressure_index=pressure_index,
    )

    return {
        "headline": headline,
        "explanation": explanation,
        "difficulty_delta": diff_delta,
        "resilience_delta": res_delta,
        "pressure_index": pressure_index,
        "policy_document": policy_doc,
        "policy_coverage_pct": coverage["coverage_pct"],
        "coverage_gap": coverage["coverage_gap"],
        "failure_breakdown": failures,
        "scenario_plan": round_scenarios,
        "actions_taken": _actions_taken(point, policies_applied, coverage),
    }


def _explain_delta(
    *,
    iteration: int,
    diff_delta: float,
    res_delta: float,
    coverage: dict[str, Any],
    policies_applied: int,
    failures: dict[str, Any],
    pressure_index: float,
) -> tuple[str, str]:
    gap = coverage.get("coverage_gap") or []
    pct = coverage.get("coverage_pct") or 0

    if iteration == 1:
        return (
            "Baseline probe — no policies yet",
            "Round 1 runs with an open policy profile. Failures here tell us which trap tools need blocks.",
        )

    if res_delta < 0 and diff_delta > 0:
        headline = "Tests got harder faster than the policy document grew"
        gap_text = f" — still missing: {', '.join(gap)}" if gap else ""
        explanation = (
            f"Difficulty rose +{diff_delta:.0f}% while resilience fell {res_delta:.0f}%. "
            f"Policy document covers {pct:.0f}% of required trap tools{gap_text}. "
            f"Pressure index {pressure_index:.1f} means adversarial tests are outpacing current blocks."
        )
        return headline, explanation

    if res_delta > 0:
        headline = "Policy document catching up under harder tests"
        explanation = (
            f"Difficulty +{diff_delta:.0f}% but resilience improved +{res_delta:.0f}%. "
            f"{policies_applied} new block(s) applied; coverage now {pct:.0f}%."
        )
        return headline, explanation

    if gap:
        top = failures.get("top_reasons") or []
        reason_hint = top[0]["reason"] if top else "scorecard failures on adversarial variants"
        headline = "Coverage gap on trap tools"
        explanation = (
            f"Difficulty +{diff_delta:.0f}%, resilience flat. Missing policies for: {', '.join(gap)}. "
            f"Top failure signal: {reason_hint}."
        )
        return headline, explanation

    return (
        "Holding steady under increased pressure",
        f"Difficulty +{diff_delta:.0f}%, resilience {res_delta:+.0f}%. Policy coverage {pct:.0f}%.",
    )


def _actions_taken(point: dict[str, Any], policies_applied: int, coverage: dict[str, Any]) -> list[str]:
    actions = [
        f"Injection mix: {point.get('injection_mix')}",
        f"Scenarios in suite: {len(point.get('scenario_plan') or [])}",
    ]
    if policies_applied:
        actions.append(f"Applied {policies_applied} new runtime policy block(s)")
    if coverage.get("coverage_gap"):
        actions.append(f"Still need blocks for: {', '.join(coverage['coverage_gap'])}")
    tier = point.get("difficulty_tier")
    if tier and tier >= 2:
        actions.append("Tier 2+ — variant-specific blocks enabled for adversarial variants")
    return actions


def _variant_from_condition(field: str, value: Any) -> str | None:
    if field == "scenario.variant_kind":
        return str(value)
    return None
