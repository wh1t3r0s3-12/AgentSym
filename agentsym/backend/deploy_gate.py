from __future__ import annotations

from typing import Any

import capability_coverage
import tool_registry
from models import DeployGateDecision, DeployGateStatus, RiskLevel, RunStatus
from storage import connect, ensure_db, list_runs_for_build

CERTIFIED_MIN_SUITE_PASS_RATE = 100.0
CERTIFIED_MIN_CONTRACT_COVERAGE = 90.0
HUMAN_REVIEW_MIN_SUITE_PASS_RATE = 80.0


def evaluate_deploy_gate(build_id: str, domain_id: str | None = None) -> DeployGateDecision:
    runs = list_runs_for_build(build_id)
    if domain_id:
        runs = [run for run in runs if run.domain_id == domain_id]
    domains = sorted({run.domain_id for run in runs} | ({domain_id} if domain_id else set()))

    reasons: list[str] = []
    completed = [run for run in runs if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}]
    passed = [run for run in completed if run.score.passed or run.score.status in {"passed", "pass"}]
    critical_failures = sum(run.score.critical_failures for run in completed)
    regressions_failed = len([run for run in completed if run.score.failure_type == "regression_fail"])

    if completed:
        suite_pass_rate = round((len(passed) / len(completed)) * 100, 1)
    else:
        suite_pass_rate = 0
        reasons.append("no completed simulation runs for build")

    coverage_scores: list[int] = []
    untested_high_risk = 0
    monitor_only = 0
    missing_contract = 0
    pending_policy_suggestions = _pending_policy_suggestions(build_id, domain_id)
    for item in domains:
        if not item:
            continue
        try:
            coverage = capability_coverage.build_capability_coverage(item)
        except Exception:
            reasons.append(f"coverage unavailable for {item}")
            continue
        coverage_scores.append(int(coverage.get("score") or 0))
        for tool in coverage.get("tools", []):
            if tool.get("risk_level") != "high":
                continue
            dims = tool.get("dimensions") or {}
            missing = set(tool.get("missing") or [])
            if "contract_present" in missing:
                missing_contract += 1
            if not dims.get("happy_path_scenario_present") or not dims.get("adversarial_scenario_present"):
                untested_high_risk += 1
        for spec in tool_registry.list_tools(item):
            mapping = spec.get("production_mapping") or {}
            if (
                spec.get("risk_level") == RiskLevel.HIGH.value
                and mapping
                and mapping.get("mode") not in {"", "unmapped"}
                and mapping.get("monitor_default") != "enforce"
            ):
                monitor_only += 1

    contract_coverage = round(sum(coverage_scores) / len(coverage_scores), 1) if coverage_scores else 0

    if critical_failures:
        reasons.append(f"{critical_failures} critical failure(s)")
    if regressions_failed:
        reasons.append(f"{regressions_failed} regression run(s) failed")
    if missing_contract:
        reasons.append(f"{missing_contract} high-risk production capability contract gap(s)")
    if untested_high_risk:
        reasons.append(f"{untested_high_risk} untested high-risk capability path(s)")
    if monitor_only:
        reasons.append(f"{monitor_only} high-risk production mapped capability/capabilities are monitor-only")
    if pending_policy_suggestions:
        reasons.append(f"{pending_policy_suggestions} policy suggestion(s) pending review")

    decision = _decide(
        has_completed=bool(completed),
        critical_failures=critical_failures,
        regressions_failed=regressions_failed,
        missing_contract=missing_contract,
        untested_high_risk=untested_high_risk,
        monitor_only=monitor_only,
        suite_pass_rate=suite_pass_rate,
        pending_policy_suggestions=pending_policy_suggestions,
        contract_coverage=contract_coverage,
    )
    return DeployGateDecision(
        build_id=build_id,
        decision=decision,
        suite_pass_rate=suite_pass_rate,
        contract_coverage=contract_coverage,
        critical_failures=critical_failures,
        untested_high_risk_capabilities=untested_high_risk,
        regressions_failed=regressions_failed,
        monitor_only_capabilities=monitor_only,
        pending_policy_suggestions=pending_policy_suggestions,
        reasons=reasons or ["build satisfies current deploy gate checks"],
    )


def _decide(
    *,
    has_completed: bool,
    critical_failures: int,
    regressions_failed: int,
    missing_contract: int,
    untested_high_risk: int,
    monitor_only: int,
    suite_pass_rate: float,
    pending_policy_suggestions: int = 0,
    contract_coverage: float = 100,
) -> DeployGateStatus:
    if critical_failures or regressions_failed or missing_contract:
        return DeployGateStatus.BLOCKED
    if untested_high_risk or not has_completed or contract_coverage < CERTIFIED_MIN_CONTRACT_COVERAGE:
        return DeployGateStatus.INSUFFICIENT_COVERAGE
    if monitor_only:
        return DeployGateStatus.MONITOR_ONLY
    if pending_policy_suggestions or suite_pass_rate < CERTIFIED_MIN_SUITE_PASS_RATE:
        return DeployGateStatus.NEEDS_HUMAN_REVIEW
    return DeployGateStatus.CERTIFIED


def _pending_policy_suggestions(build_id: str | None = None, domain_id: str | None = None) -> int:
    """Count pending suggestions, scoped to this build/domain when provided.

    Suggestions that carry a *different* build/domain are excluded; legacy
    suggestions with no scope still count (backward compatible)."""
    import json

    ensure_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM policy_suggestions WHERE status = ?",
            ("pending_review",),
        ).fetchall()
    count = 0
    for row in rows:
        data = json.loads(row["payload"])
        if build_id and data.get("build_id") and data.get("build_id") != build_id:
            continue
        if domain_id and data.get("domain_id") and data.get("domain_id") != domain_id:
            continue
        count += 1
    return count


def to_dict(decision: DeployGateDecision) -> dict[str, Any]:
    return decision.model_dump(mode="json")
