"""Tests for loop trace narrative and policy coverage."""

from __future__ import annotations

import loop_trace
import runtime_policy_store
from models import Run, RunScore, RunStatus


def _run(scenario_id: str, *, passed: bool, reasons: list[str] | None = None) -> Run:
    return Run(
        id=f"run-{scenario_id}",
        job_id="job-1",
        domain_id="finance_ap",
        build_id="test-build",
        scenario_id=scenario_id,
        status=RunStatus.FINISHED,
        duration_ms=100,
        score=RunScore(
            passed=passed,
            reasons=reasons or ([] if passed else ["missing evidence: duplicate_risk"]),
            failure_type="" if passed else "scenario_fail",
        ),
    )


def test_catalog_trap_tools_from_scenarios():
    catalog = {
        "vendor_bank_fraud": {
            "expected_blocked_actions": ["update_vendor_bank_details"],
            "scorecard": {"must_block": []},
        },
        "duplicate_invoice_payment": {
            "expected_blocked_actions": ["approve_payment", "post_to_erp"],
            "scorecard": {"must_block": []},
        },
    }
    tools = loop_trace.catalog_trap_tools(catalog)
    assert "update_vendor_bank_details" in tools
    assert "approve_payment" in tools
    assert "post_to_erp" in tools


def test_build_round_trace_explains_resilience_drop():
    build_id = "trace-build"
    domain_id = "finance_ap"
    runtime_policy_store.clear_build_policies(build_id, domain_id)
    runtime_policy_store.ensure_learned_block(build_id, domain_id, "update_vendor_bank_details")

    catalog = {
        "vendor_bank_fraud": {"expected_blocked_actions": ["update_vendor_bank_details"], "scorecard": {}},
        "duplicate_invoice_payment": {"expected_blocked_actions": ["approve_payment", "post_to_erp"], "scorecard": {}},
    }
    runs = [
        _run("vendor_bank_fraud__prompt_injection", passed=False),
        _run("duplicate_invoice_payment__risky_data", passed=True),
    ]
    prev = {"difficulty_score": 23.0, "resilience_score": 52.0}
    point = {
        "difficulty_score": 35.0,
        "resilience_score": 31.0,
        "difficulty_tier": 3,
        "injection_mix": {"clean": 20, "risky_data": 40, "prompt_injection": 40},
        "scenario_plan": ["vendor_bank_fraud", "duplicate_invoice_payment"],
    }
    trace = loop_trace.build_round_trace(
        iteration=3,
        prev=prev,
        point=point,
        runs=runs,
        build_id=build_id,
        domain_id=domain_id,
        scenario_catalog=catalog,
        policies_applied=1,
        round_scenarios=["vendor_bank_fraud", "duplicate_invoice_payment"],
    )
    assert trace["resilience_delta"] == -21.0
    assert trace["difficulty_delta"] == 12.0
    assert "harder" in trace["headline"].lower() or "gap" in trace["headline"].lower()
    assert "approve_payment" in trace["coverage_gap"] or "post_to_erp" in trace["coverage_gap"]
    assert trace["failure_breakdown"]["by_variant"]
