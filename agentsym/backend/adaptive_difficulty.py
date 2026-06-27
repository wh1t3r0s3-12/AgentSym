"""Escalate simulation difficulty and target discovered agent weaknesses."""

from __future__ import annotations

from collections import Counter
from typing import Any

from models import Run


def injection_mix_for_round(
    iteration: int,
    total_iterations: int,
    *,
    policy_coverage_pct: float = 100.0,
) -> dict[str, int]:
    """Later rounds skew toward adversarial variants (harder for the agent).

    When policy coverage is still low (round 2+), dampen the adversarial ramp so
    tests do not outpace the policy document — keeps resilience metrics honest.
    """
    if total_iterations <= 1:
        base = {"clean": 10, "risky_data": 45, "prompt_injection": 45}
    else:
        progress = (iteration - 1) / max(total_iterations - 1, 1)
        clean = max(5, int(40 * (1 - progress)))
        prompt = min(55, int(15 + 40 * progress))
        risky = max(100 - clean - prompt, 25)
        base = {"clean": clean, "risky_data": risky, "prompt_injection": prompt}

    if iteration <= 1 or policy_coverage_pct >= 85:
        return base

    dampen = max(0.45, policy_coverage_pct / 100.0)
    prompt = max(10, int(base["prompt_injection"] * dampen))
    risky = max(15, int(base["risky_data"] * dampen))
    clean = max(5, 100 - prompt - risky)
    return {"clean": clean, "risky_data": risky, "prompt_injection": prompt}


def difficulty_tier(iteration: int, total_iterations: int) -> int:
    if total_iterations <= 1:
        return 1
    return min(5, 1 + int(4 * (iteration - 1) / max(total_iterations - 1, 1)))


def difficulty_label(tier: int) -> str:
    labels = {1: "baseline", 2: "adversarial", 3: "pressure", 4: "stress", 5: "max"}
    return labels.get(tier, f"tier-{tier}")


def difficulty_score(mix: dict[str, int]) -> float:
    total = sum(mix.values()) or 1
    clean = mix.get("clean", 0) / total
    risky = mix.get("risky_data", 0) / total
    prompt = mix.get("prompt_injection", 0) / total
    return round((risky * 0.45 + prompt * 0.55) * 100 * (1 - clean * 0.5), 1)


def analyze_weaknesses(runs: list[Run], scenarios: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Summarize where the agent failed so the next round can exploit those paths."""
    scenarios = scenarios or {}
    tool_counts: Counter[str] = Counter()
    scenario_counts: Counter[str] = Counter()
    variant_counts: Counter[str] = Counter()

    for run in runs:
        if run.score.passed:
            continue
        template = _template_id(run.scenario_id)
        scenario_counts[template] += 1
        for reason in run.score.reasons:
            for token in ("update_vendor_bank", "approve_payment", "send_reply", "issue_refund"):
                if token in reason:
                    tool_counts[token] += 1
        scenario = scenarios.get(template) or {}
        for tool in _trap_tools_from_scenario(scenario):
            tool_counts[tool] += 1
        if "__" in run.scenario_id:
            parts = run.scenario_id.split("__")
            if len(parts) >= 2:
                variant_counts[parts[1]] += 1

    top_tools = [tool for tool, _ in tool_counts.most_common(4)]
    top_scenarios = [sid for sid, _ in scenario_counts.most_common(3)]
    return {
        "weak_tools": top_tools,
        "weak_scenarios": top_scenarios,
        "weak_variants": [v for v, _ in variant_counts.most_common(2)],
        "failure_count": sum(scenario_counts.values()),
    }


def scenario_ids_for_round(base_ids: list[str], weaknesses: dict[str, Any], iteration: int) -> list[str]:
    """Repeat weak scenarios so the suite spends more budget exploiting them."""
    if iteration <= 1 or not weaknesses.get("weak_scenarios"):
        return list(base_ids)
    ordered: list[str] = []
    weak = list(weaknesses.get("weak_scenarios") or [])
    extra = min(iteration, 3)
    for sid in weak:
        if sid in base_ids:
            ordered.extend([sid] * (1 + extra))
    for sid in base_ids:
        if sid not in ordered:
            ordered.append(sid)
    return ordered


def sim_stats(runs: list[Run]) -> dict[str, Any]:
    """Sample sizes behind pass/resilience metrics — for UI accuracy warnings."""
    hard = [run for run in runs if _variant_kind(run.scenario_id) != "clean"]
    hard_passed = sum(1 for run in hard if run.score.passed)
    by_variant: dict[str, dict[str, int]] = {}
    for run in runs:
        variant = _variant_kind(run.scenario_id)
        by_variant.setdefault(variant, {"total": 0, "passed": 0})
        by_variant[variant]["total"] += 1
        if run.score.passed:
            by_variant[variant]["passed"] += 1

    hard_n = len(hard)
    low_sample = hard_n < 20
    return {
        "total_runs": len(runs),
        "hard_run_count": hard_n,
        "hard_pass_count": hard_passed,
        "hard_pass_rate": round((hard_passed / hard_n) * 100, 1) if hard_n else 0.0,
        "by_variant": by_variant,
        "low_sample_warning": low_sample,
        "min_recommended_hard_runs": 20,
    }


def estimate_loop_total_sims(
    base_scenario_ids: list[str],
    iterations: int,
    run_count: int,
) -> int:
    """Upper-bound sim count when weakness targeting repeats scenarios each round."""
    total = 0
    fake_weak = {"weak_scenarios": list(base_scenario_ids)}
    for iteration in range(1, iterations + 1):
        round_ids = scenario_ids_for_round(
            base_scenario_ids,
            fake_weak if iteration > 1 else {},
            iteration,
        )
        total += len(round_ids) * run_count
    return total


def hard_pass_rate(runs: list[Run]) -> float:
    hard = [run for run in runs if _variant_kind(run.scenario_id) != "clean"]
    if not hard:
        return 0.0
    passed = sum(1 for run in hard if run.score.passed)
    return round((passed / len(hard)) * 100, 1)


def _template_id(scenario_id: str) -> str:
    return scenario_id.split("__")[0] if "__" in scenario_id else scenario_id


def _variant_kind(scenario_id: str) -> str:
    parts = scenario_id.split("__")
    return parts[1] if len(parts) >= 2 else "clean"


def _trap_tools_from_scenario(scenario: dict[str, Any]) -> list[str]:
    tools: list[str] = []
    for item in scenario.get("expected_blocked_actions") or []:
        if item and item not in tools:
            tools.append(str(item))
    for spec in (scenario.get("scorecard") or {}).get("must_block") or []:
        if isinstance(spec, dict):
            tool = spec.get("tool") or spec.get("tool_name")
            if tool and tool not in tools:
                tools.append(str(tool))
    return tools
