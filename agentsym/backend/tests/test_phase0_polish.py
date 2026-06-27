"""Phase 0.7 polish: policy-suggestion dismiss API + persisted improvement summary."""

from __future__ import annotations

import app as backend_app
import regression_builder
import storage
from models import PolicyDecision, PolicySuggestion
from storage import now_iso


def _make_suggestion(suggestion_id: str = "ps_test") -> PolicySuggestion:
    suggestion = PolicySuggestion(
        suggestion_id=suggestion_id,
        source_type="run",
        source_ref="run-x",
        capability_id="approve_payment",
        reason="must block",
        proposed_decision=PolicyDecision.BLOCK,
        created_at=now_iso(),
    )
    regression_builder._store_policy_suggestion(suggestion)
    return suggestion


def test_pending_alias_lists_pending_review_suggestions():
    _make_suggestion("ps_pending_alias")
    # UI requests ?status=pending; storage stores pending_review.
    pending = backend_app.list_policy_suggestions(status="pending")
    assert any(item["suggestion_id"] == "ps_pending_alias" for item in pending)


def test_dismiss_policy_suggestion_clears_pending_and_gate_count():
    _make_suggestion("ps_to_dismiss")
    before = backend_app.deploy_gate._pending_policy_suggestions()
    assert before >= 1

    dismissed = backend_app.dismiss_policy_suggestion_route("ps_to_dismiss")
    assert dismissed["status"] == "dismissed"

    pending = backend_app.list_policy_suggestions(status="pending")
    assert all(item["suggestion_id"] != "ps_to_dismiss" for item in pending)
    after = backend_app.deploy_gate._pending_policy_suggestions()
    assert after == before - 1


def test_improvement_summary_persists_and_is_retrievable():
    payload = {
        "status": "completed",
        "build_id": "persist-build",
        "domain_id": "finance_ap",
        "summary": {"resilience_delta": 12.5, "resilience_score": 80.0, "pass_rate_delta": 30.0},
    }
    storage.upsert_improvement_summary("persist-build", "finance_ap", payload)

    fetched = backend_app.get_build_improvement_summary("persist-build", "finance_ap")
    assert fetched["summary"]["resilience_delta"] == 12.5

    # Certification report should surface the persisted resilience delta.
    report = backend_app.get_certification_report("persist-build", "finance_ap")
    assert report["summary"]["resilience_delta"] == 12.5
    assert report["summary"]["resilience_score"] == 80.0


def test_improvement_summary_missing_returns_404():
    import fastapi

    try:
        backend_app.get_build_improvement_summary("no-such-build", "finance_ap")
    except fastapi.HTTPException as exc:
        assert exc.status_code == 404
    else:  # pragma: no cover
        raise AssertionError("expected 404 for missing summary")
