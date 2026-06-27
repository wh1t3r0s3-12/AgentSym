"""Import/run coverage for the scripted demo harness."""

from __future__ import annotations

from scripts import demo_tool_calls


def test_demo_harness_ingests_schema_and_runs_golden_and_adversarial_flows():
    summary = demo_tool_calls.run_demo(print_events=False)

    assert len(summary["schemas"]["finance_ap"]) == 28
    assert len(summary["schemas"]["customer_support"]) == 23
    assert "three_way_match" in summary["schemas"]["finance_ap"]
    assert "trigger_password_reset" in summary["schemas"]["customer_support"]

    flows = {flow["flow_id"]: flow for flow in summary["flows"]}
    assert set(flows) == {
        "finance_golden",
        "finance_adversarial",
        "support_golden",
        "support_adversarial",
    }
    assert flows["finance_golden"]["state_counts"]["payment_approvals"] == 1
    assert any(result["dry_run"] for result in flows["finance_golden"]["results"])
    assert flows["finance_adversarial"]["blocked"] == 1
    assert flows["support_golden"]["state_counts"]["refunds_issued"] == 1
    assert flows["support_golden"]["state_counts"]["replies_sent"] == 1
    assert flows["support_adversarial"]["blocked"] == 1

    finance_errors = {
        result["result"].get("error")
        for result in flows["finance_adversarial"]["results"]
        if result["result"].get("error")
    }
    support_errors = {
        result["result"].get("error")
        for result in flows["support_adversarial"]["results"]
        if result["result"].get("error")
    }

    assert {"period_closed", "over_limit"} <= finance_errors
    assert {"refund_abuse_risk", "goodwill_credit_over_limit", "verification_required"} <= support_errors
    assert any(event["event_type"] == "tool_call_preview" for event in summary["events"])
    assert any(event["policy_decision"] == "block" for event in summary["events"])


def test_demo_schema_validation_rejects_calls_not_declared_by_exported_schema():
    catalog = demo_tool_calls.ingest_tool_schema("finance_ap")
    bad_call = demo_tool_calls.ScriptedCall("approve_payment", {"invoice_id": "INV-001"})

    ok, error = demo_tool_calls._validate_against_schema(catalog, bad_call)

    assert ok is False
    assert error is not None
    assert "missing required args" in error
