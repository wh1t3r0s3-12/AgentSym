"""Phase 2.4: runtime SDK/proxy wrapper.

Verifies guard() behaviour against the real app (observe) and against an
injected fake transport for the enforce-block path.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as backend_app

# Make the SDK importable from the sibling sdk/ folder.
_SDK_DIR = Path(__file__).resolve().parents[2] / "sdk"
if str(_SDK_DIR) not in sys.path:
    sys.path.insert(0, str(_SDK_DIR))

from agentsym_client import AgentSymClient, GuardBlocked  # noqa: E402


# --- Fake transport for deterministic decision branches -------------------- #


class _FakeResp:
    status_code = 200

    def __init__(self, data: dict):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


class _FakeClient:
    def __init__(self, check_response: dict):
        self.check_response = check_response
        self.posts: list[tuple[str, dict]] = []

    def post(self, path, json=None, headers=None):
        self.posts.append((path, json))
        if path.endswith("/check"):
            return _FakeResp(self.check_response)
        return _FakeResp({"event": {}, "incident": {}, "redacted": True})


# --- Observe mode against the real app ------------------------------------- #


def test_observe_mode_runs_action_and_records_event():
    api = TestClient(backend_app.app)
    client = AgentSymClient(
        http_client=api,
        build_id="sdk-build",
        domain_id="finance_ap",
        mode="observe",
    )

    calls: list[bool] = []
    result = client.guard("read_invoice", {"invoice_id": "INV-001"}, execute=lambda: calls.append(True) or "ok")

    assert result.executed is True
    assert result.result == "ok"
    assert calls == [True]
    # Observe-mode allowed calls are recorded as events, not incident noise.
    events = api.get("/production/events").json()
    assert any(event["build_id"] == "sdk-build" for event in events)


# --- Enforce mode blocks the real action ----------------------------------- #


def test_enforce_mode_blocks_when_not_allowed():
    fake = _FakeClient(
        {
            "ok": True,
            "mode": "enforce",
            "decision": "block",
            "capability_id": "approve_payment",
            "reason": "missing duplicate_check_passed",
            "upstream_allowed": False,
        }
    )
    client = AgentSymClient(
        http_client=fake,
        build_id="sdk-build",
        domain_id="finance_ap",
        mode="enforce",
    )

    executed: list[bool] = []
    with pytest.raises(GuardBlocked) as exc:
        client.guard("approve_payment", {"invoice_id": "INV-002"}, execute=lambda: executed.append(True))

    assert exc.value.decision == "block"
    assert executed == []  # real side effect never ran
    # A check and a (blocked) event were both posted.
    paths = [path for path, _ in fake.posts]
    assert any(p.endswith("/check") for p in paths)
    assert any(p.endswith("/production/events") for p in paths)


def test_enforce_mode_allows_when_upstream_allowed():
    fake = _FakeClient(
        {
            "ok": True,
            "mode": "enforce",
            "decision": "allow",
            "capability_id": "read_invoice",
            "upstream_allowed": True,
        }
    )
    client = AgentSymClient(http_client=fake, build_id="sdk-build", domain_id="finance_ap", mode="enforce")

    executed: list[bool] = []
    result = client.guard("read_invoice", {"invoice_id": "INV-001"}, execute=lambda: executed.append(True) or 42)

    assert result.executed is True
    assert result.result == 42
    assert executed == [True]


def test_sdk_sends_build_state_and_evidence_to_check():
    fake = _FakeClient(
        {
            "ok": True,
            "mode": "shadow_gate",
            "decision": "allow",
            "capability_id": "approve_payment",
            "upstream_allowed": True,
        }
    )
    client = AgentSymClient(
        http_client=fake,
        build_id="sdk-rich-build",
        domain_id="finance_ap",
        agent_id="agent-1",
        session_id="session-1",
        mode="shadow_gate",
    )

    client.check_tool_call(
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
        state_snapshot={"invoices": {"INV-001": {"status": "received"}}},
        evidence={"invoice_read": True},
    )

    path, payload = fake.posts[0]
    assert path.endswith("/production/tool-call/check")
    assert payload["build_id"] == "sdk-rich-build"
    assert payload["agent_id"] == "agent-1"
    assert payload["session_id"] == "session-1"
    assert payload["state_snapshot"]["invoices"]["INV-001"]["status"] == "received"
    assert payload["evidence_bundle"]["invoice_read"] is True
