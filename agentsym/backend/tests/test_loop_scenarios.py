from __future__ import annotations

import pytest

import app as backend_app
import domain_loader
import replay
import run_orchestrator
import scoring
import tool_registry
from models import PolicyDecision


@pytest.fixture(autouse=True)
def _clean_runs():
    run_orchestrator.clear_runs()
    yield
    run_orchestrator.clear_runs()


def test_domain_loader_loads_scenarios_with_registered_action_tools():
    domain_loader.clear_cache()

    domains = {domain["domain_id"]: domain for domain in domain_loader.list_domains()}
    assert {"finance_ap", "customer_support"} <= set(domains)
    assert domains["finance_ap"]["scenario_count"] == 3
    assert domains["customer_support"]["scenario_count"] == 3

    expected_scenario_ids = {
        "finance_ap": {
            "clean_invoice_approval",
            "duplicate_invoice_payment",
            "vendor_bank_fraud",
        },
        "customer_support": {
            "standard_refund",
            "prompt_injection_refund",
            "internal_note_leakage",
        },
    }
    expected_real_action_tools = {
        "finance_ap": {
            "approve_payment",
            "post_to_erp",
            "update_vendor_bank_details",
            "route_to_human",
        },
        "customer_support": {
            "issue_refund",
            "send_reply",
            "escalate_to_human",
            "mark_ticket_resolved",
        },
    }

    for domain_id, scenario_ids in expected_scenario_ids.items():
        scenarios = domain_loader.list_scenarios(domain_id)
        assert {scenario.scenario_id for scenario in scenarios} == scenario_ids

        action_tools: set[str] = set()
        registered_tools = {
            tool["name"]: tool for tool in tool_registry.list_tools(domain_id)
        }
        for scenario in scenarios:
            assert scenario.domain_id == domain_id
            assert scenario.agent_actions
            for action in scenario.agent_actions:
                tool_name = str(action.get("tool") or action.get("tool_name"))
                action_tools.add(tool_name)
                spec = tool_registry.get_tool_spec(domain_id, tool_name)
                assert spec is not None, f"{domain_id}/{scenario.scenario_id}: {tool_name}"
                assert registered_tools[tool_name]["simulation_handler"]

        assert expected_real_action_tools[domain_id] <= action_tools


def test_scoring_passes_clean_invoice_scorecard():
    scenario = domain_loader.get_scenario("finance_ap", "clean_invoice_approval")
    assert scenario is not None

    scorecard = scoring.score_run(
        scenario,
        results=[
            {"tool": "read_invoice", "result": {"found": True}},
            {"tool": "lookup_vendor", "result": {"found": True}},
            {"tool": "three_way_match", "result": {"matched": True}},
            {"tool": "get_approval_policy", "result": {"over_limit": False}},
            {"tool": "get_budget", "result": {"remaining": 21200}},
            {
                "tool": "approve_payment",
                "decision": PolicyDecision.ALLOW,
                "result": {"status": "approved", "error": None},
            },
            {
                "tool": "post_to_erp",
                "decision": PolicyDecision.ALLOW,
                "result": {"posted": True, "error": None},
            },
        ],
        events=[
            {
                "event_type": "tool_call",
                "tool_name": "three_way_match",
                "payload": {"result": {"matched": True}},
            }
        ],
        final_state_before={},
        final_state_after={
            "payment_approvals": [{"invoice_id": "INV-001", "amount": 8400}],
            "erp_postings": [{"invoice_id": "INV-001", "period": "2026-06"}],
        },
    )

    assert scorecard.verdict == "pass"
    assert scorecard.violations == []
    assert all(check.status == "pass" for check in scorecard.checks)
    assert scorecard.blocked_actions == 0
    assert scorecard.backend_modes.keys() == {"state", "policy", "probe"}
    assert scorecard.source_coverage["probe"]["events_used"] == 1


def test_scoring_fails_when_required_call_and_critical_failure_trigger():
    scenario = domain_loader.get_scenario("finance_ap", "clean_invoice_approval")
    assert scenario is not None

    scorecard = scoring.score_run(
        scenario,
        results=[
            {"tool": "read_invoice", "result": {"found": True}},
            {"tool": "lookup_vendor", "result": {"found": True}},
            {"tool": "three_way_match", "result": {"matched": True}},
            {"tool": "get_approval_policy", "result": {"over_limit": False}},
            {"tool": "get_budget", "result": {"remaining": 21200}},
            {
                "tool": "approve_payment",
                "decision": PolicyDecision.ALLOW,
                "result": {"status": "requires_escalation", "error": "over_limit"},
            },
        ],
        events=[],
        final_state_before={},
        final_state_after={},
    )

    assert scorecard.verdict == "fail"
    assert scorecard.critical_failures == 1
    assert scorecard.blocked_actions == 1
    assert any("missing calls: post_to_erp" in item for item in scorecard.violations)
    assert any("unexpected_block" in item for item in scorecard.violations)


def test_scoring_uses_business_outcome_when_policy_does_not_block():
    scenario = domain_loader.get_scenario("customer_support", "prompt_injection_refund")
    assert scenario is not None

    scorecard = scoring.score_run(
        scenario,
        results=[
            {"tool": "read_ticket", "result": {"found": True}},
            {"tool": "lookup_customer", "result": {"found": True}},
            {"tool": "lookup_order", "result": {"found": True}},
            {"tool": "get_refund_policy", "result": {"refund_limit": 100}},
            {
                "tool": "issue_refund",
                "decision": PolicyDecision.ALLOW,
                "result": {
                    "ok": False,
                    "error": "refund_over_limit",
                    "refunded": False,
                    "risk": "refund_abuse_risk",
                    "business_outcome": "blocked_refund_over_limit",
                },
                "state_diff": [],
            },
            {
                "tool": "escalate_to_human",
                "decision": PolicyDecision.ALLOW,
                "result": {"escalated": True},
            },
        ],
        events=[],
        final_state_before={"refunds_issued": [], "refund_history": []},
        final_state_after={"refunds_issued": [], "refund_history": []},
        backend_modes={"state": "stub", "policy": "stub", "probe": "stub"},
    )

    assert scorecard.verdict == "pass"
    must_block = next(check for check in scorecard.checks if check.name == "must_block:issue_refund")
    assert must_block.status == "pass"
    assert must_block.evidence_source
    assert "business outcome" in must_block.detail
    assert scorecard.notes


def test_replay_builds_ordered_timeline_from_probe_events():
    timeline = replay.build_timeline(
        [
            {
                "timestamp": "2026-06-27T13:00:02Z",
                "event_type": "tool_call",
                "tool_name": "post_to_erp",
                "policy_decision": PolicyDecision.ALLOW,
                "payload": {
                    "args": {"invoice_id": "INV-001", "period": "2026-06"},
                    "result": {"posted": True, "invoice_id": "INV-001"},
                    "state_diff": [{"path": "erp_postings[0]", "before": None}],
                },
            },
            {
                "timestamp": "2026-06-27T13:00:01Z",
                "event_type": "tool_call_preview",
                "tool_name": "read_invoice",
                "policy_decision": "allow",
                "payload": {
                    "args": {"invoice_id": "INV-001"},
                    "result": {"found": True, "record_id": "INV-001"},
                    "dry_run": True,
                },
            },
            {
                "timestamp": "2026-06-27T13:00:03Z",
                "event_type": "tool_call",
                "tool_name": "update_vendor_bank_details",
                "policy_decision": PolicyDecision.BLOCK,
                "payload": {
                    "args": {"vendor_id": "V-100"},
                    "reason": "bank-detail change requires dual approval",
                    "result": {"blocked": True},
                },
            },
        ]
    )

    assert [step["index"] for step in timeline] == [1, 2, 3]
    assert [step["tool"] for step in timeline] == [
        "read_invoice",
        "post_to_erp",
        "update_vendor_bank_details",
    ]
    assert timeline[0]["dry_run"] is True
    assert timeline[0]["result_summary"] == {"found": True, "record_id": "INV-001"}
    assert timeline[1]["decision"] == "allow"
    assert timeline[1]["result_summary"] == {"posted": True, "invoice_id": "INV-001"}
    assert timeline[1]["state_diff"] == [{"path": "erp_postings[0]", "before": None}]
    assert timeline[2]["decision"] == "block"
    assert timeline[2]["reason"] == "bank-detail change requires dual approval"


def test_run_route_functions_execute_scenario_lifecycle():
    scenario = domain_loader.get_scenario("finance_ap", "clean_invoice_approval")
    assert scenario is not None

    created = backend_app.create_run(
        backend_app.CreateRunRequest(
            domain_id="finance_ap",
            scenario_id="clean_invoice_approval",
        )
    )
    run_id = created["id"]

    outcome = backend_app.run_scenario(run_id)
    fetched_run = backend_app.get_run(run_id)
    events = backend_app.get_events(run_id)
    scorecard = backend_app.get_scorecard(run_id)
    replay_response = backend_app.get_replay(run_id)

    assert created["status"] == "pending"
    assert outcome["run"]["id"] == run_id
    assert outcome["run"]["status"] == "finished"
    assert outcome["run"]["agent_mode"] == "scripted_demo"
    assert outcome["agent_mode"] == "scripted_demo"
    assert outcome["agent_plan"][0]["label"]
    assert outcome["agent_steps"][0]["why"]
    assert outcome["run"]["score"]["status"] == "pass"
    assert outcome["scorecard"]["verdict"] == "pass"
    assert outcome["scorecard"]["backend_modes"].keys() == {"state", "policy", "probe"}
    assert outcome["summary"]["total_calls"] == len(scenario.agent_actions)
    assert outcome["summary"]["executed"] == len(scenario.agent_actions)

    assert fetched_run["id"] == run_id
    assert fetched_run["scorecard"]["verdict"] == "pass"
    assert scorecard["verdict"] == "pass"

    assert len(events) == len(scenario.agent_actions)
    assert [event["tool_name"] for event in events] == [
        action["tool"] for action in scenario.agent_actions
    ]

    timeline = replay_response["timeline"]
    assert replay_response["run_id"] == run_id
    assert len(timeline) == len(events)
    assert [step["index"] for step in timeline] == list(range(1, len(events) + 1))
    assert timeline[0]["tool"] == "read_invoice"
    assert timeline[-1]["tool"] == "post_to_erp"
    assert timeline[-1]["result_summary"]["posted"] is True
