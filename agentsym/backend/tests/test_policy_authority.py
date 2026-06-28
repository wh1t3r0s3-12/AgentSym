"""Workstream B: policy authority chain (#1 fidelity, #2 versions, #6 scoping)."""

from __future__ import annotations

import deploy_gate
import policy_engine
import runtime_policy_store
import storage
import tool_gateway
from adapters import state_adapter
from models import PolicyDecision, PolicySuggestion, PolicyVersion, ToolSpec


# --- #1: apply_suggestion preserves the proposed condition ----------------- #


def test_apply_suggestion_preserves_proposed_condition():
    suggestion = PolicySuggestion(
        suggestion_id="ps_cond",
        capability_id="approve_payment",
        proposed_condition={"field": "args.amount", "operator": "gt", "value": 500},
        proposed_decision=PolicyDecision.BLOCK,
    )
    policy = runtime_policy_store.apply_suggestion(suggestion, "b-cond", "finance_ap")
    assert policy.condition.field == "args.amount"
    assert policy.condition.operator == "gt"
    assert policy.condition.value == 500


# --- #2: active policy_versions are enforced by the engine ----------------- #


def test_active_policy_version_is_enforced():
    storage.upsert_policy_version(
        PolicyVersion(
            policy_id="vp_block_bank",
            version=1,
            status="active",
            applies_to="update_vendor_bank_details",
            domain_id="finance_ap",
            condition={"field": "tool.name", "operator": "always", "value": True},
            decision=PolicyDecision.BLOCK,
            severity="high",
        )
    )
    versioned = policy_engine._versioned_policies("finance_ap")
    assert any(p.applies_to == "update_vendor_bank_details" for p in versioned)

    state_adapter.ensure_run_state("ver-run", "finance_ap")
    result = tool_gateway.execute_tool_call(
        "ver-run",
        "finance_ap",
        "update_vendor_bank_details",
        {"vendor_id": "V-100", "new_bank_details": {"iban": "DE00"}},
    )
    assert result.decision == PolicyDecision.BLOCK


def test_draft_policy_version_is_not_enforced():
    storage.upsert_policy_version(
        PolicyVersion(
            policy_id="vp_draft",
            version=1,
            status="draft",
            applies_to="read_invoice",
            domain_id="finance_ap",
            condition={"field": "tool.name", "operator": "always", "value": True},
            decision=PolicyDecision.BLOCK,
        )
    )
    assert all(p.applies_to != "read_invoice" for p in policy_engine._versioned_policies("finance_ap"))


# --- #6: pending-suggestion count is build/domain scoped ------------------- #


def test_pending_suggestion_count_is_build_scoped():
    import regression_builder

    regression_builder._store_policy_suggestion(
        PolicySuggestion(suggestion_id="ps_a", capability_id="approve_payment", build_id="build-a", domain_id="finance_ap")
    )
    regression_builder._store_policy_suggestion(
        PolicySuggestion(suggestion_id="ps_b", capability_id="issue_refund", build_id="build-b", domain_id="customer_support")
    )

    assert deploy_gate._pending_policy_suggestions("build-a", "finance_ap") == 1
    assert deploy_gate._pending_policy_suggestions("build-b", "customer_support") == 1
    # No scope -> counts all pending (backward compatible).
    assert deploy_gate._pending_policy_suggestions() == 2
