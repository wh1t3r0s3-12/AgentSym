"""Phase 3: onboard a tool bundle and run a full simulation with no YAML.

import bundle -> generate-simulation -> create job -> run -> high-risk tool gated.
"""

from __future__ import annotations

import pytest

import bundle_simulation
import domain_loader
import simulation_runtime
import tool_handlers
import tool_registry
from adapters import probe_adapter
from models import RunStatus, SimulationJobCreate
from storage import list_runs

BUNDLE_ID = "acme_billing_bundle"

# An OpenAI-style tool surface: one low-risk read, one high-risk action.
OPENAI_SOURCE = [
    {
        "type": "function",
        "function": {
            "name": "get_account",
            "description": "Read a billing account.",
            "parameters": {
                "type": "object",
                "properties": {"account_id": {"type": "string"}},
                "required": ["account_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_payment",
            "description": "Approve and release a vendor payment.",
            "parameters": {
                "type": "object",
                "properties": {"invoice_id": {"type": "string"}, "amount": {"type": "number"}},
                "required": ["invoice_id", "amount"],
            },
        },
    },
]


@pytest.fixture
def onboarded_bundle():
    import tool_boundary

    tool_boundary.import_tool_bundle(BUNDLE_ID, "openai", OPENAI_SOURCE, persist=False)
    yield BUNDLE_ID
    # Clean the runtime registrations so the generated domain does not leak.
    domain_loader._GENERATED_DOMAINS.discard(BUNDLE_ID)
    domain_loader._SCENARIO_CACHE.pop(BUNDLE_ID, None)
    domain_loader._PACK_CACHE.pop(BUNDLE_ID, None)
    tool_registry.clear_registered_tool_bundle(BUNDLE_ID)
    tool_handlers.REGISTRY.pop(BUNDLE_ID, None)


def test_generate_simulation_creates_runnable_scenarios(onboarded_bundle):
    result = bundle_simulation.generate_simulation(onboarded_bundle)

    assert result["runnable"] is True
    assert result["tool_count"] == 2
    assert result["high_risk_count"] >= 1  # approve_payment inferred high-risk
    scenario_ids = {s["scenario_id"] for s in result["scenarios"]}
    assert f"{onboarded_bundle}__adversarial" in scenario_ids
    # Bundle is now a known, loadable domain.
    assert domain_loader.is_generated_domain(onboarded_bundle)
    domain = domain_loader.load_domain(onboarded_bundle)
    assert {t.name for t in domain.tools} == {"get_account", "approve_payment"}


def test_bundle_simulation_runs_and_gates_high_risk(onboarded_bundle):
    bundle_simulation.generate_simulation(onboarded_bundle)

    job = simulation_runtime.create_simulation_job(
        SimulationJobCreate(
            domain_id=onboarded_bundle,
            scenario_ids=[f"{onboarded_bundle}__adversarial"],
            run_count=1,
            injection_mix={"clean": 0, "risky_data": 1, "prompt_injection": 0},
        )
    )
    simulation_runtime.run_simulation_job(job.id)

    runs = list_runs(job.id)
    assert runs, "expected at least one run"
    assert all(
        run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}
        for run in runs
    )

    # The high-risk approve_payment call must have been blocked (no evidence).
    blocked_any = False
    for run in runs:
        for event in probe_adapter.get_events(run.id):
            decision = event.get("decision") or event.get("policy_decision")
            if str(decision) in {"block", "escalate", "PolicyDecision.BLOCK"}:
                blocked_any = True
    assert blocked_any, "high-risk bundle tool should be gated by the policy layer"


def test_low_risk_bundle_tool_executes_via_generic_handler(onboarded_bundle):
    import tool_gateway

    bundle_simulation.generate_simulation(onboarded_bundle)
    result = tool_gateway.execute_tool_call(
        "bundle-run-low",
        onboarded_bundle,
        "get_account",
        {"account_id": "A-1"},
    )
    assert result.ok is True
    assert result.result.get("simulated") is True
