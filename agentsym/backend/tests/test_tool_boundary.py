from __future__ import annotations

import tempfile
from pathlib import Path
from uuid import uuid4

import httpx

import app as backend_app
import storage
import tool_boundary
import tool_registry
from adapters import policy_adapter, probe_adapter
from models import BoundaryMode, PolicyDecision, PolicyResult


def _mcp_source(call_endpoint: str = "http://provider.example/agent/tools/call") -> dict:
    return {
        "tools": [
            {
                "name": "Send Reply",
                "description": "Send a customer-visible support reply.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "ticket_id": {"type": "string", "description": "Ticket id."},
                        "body": {"type": "string", "description": "Reply body."},
                    },
                    "required": ["ticket_id", "body"],
                },
                "outputSchema": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean", "description": "Whether the call was accepted."},
                        "sent": {"type": "boolean", "description": "Whether the reply was sent."},
                    },
                },
                "annotations": {"readOnlyHint": False},
            }
        ],
        "tool_call_endpoint": call_endpoint,
    }


def _mixed_mcp_source() -> dict:
    return {
        "tools": [
            _mcp_source()["tools"][0],
            {
                "name": "lookup_ticket",
                "description": "Read a support ticket.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "ticket_id": {"type": "string", "description": "Ticket id."},
                    },
                    "required": ["ticket_id"],
                },
                "outputSchema": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean", "description": "Whether the call succeeded."},
                        "found": {"type": "boolean", "description": "Whether the ticket exists."},
                    },
                },
                "annotations": {"readOnlyHint": True},
            },
        ],
        "tool_call_endpoint": "http://provider.example/agent/tools/call",
    }


def _register_bundle(bundle_id: str) -> None:
    tool_boundary.import_tool_bundle(
        bundle_id,
        "mcp",
        _mcp_source(),
        options={"mode": "proxy"},
    )


def _block_all(*_args):
    return PolicyResult(decision=PolicyDecision.BLOCK, reason="missing approval", severity="high")


def _isolated_db_path() -> Path:
    # Use the OS temp dir (not cwd) so isolated test DBs never litter backend/.
    # A session finalizer in tests/conftest.py sweeps any leftovers.
    return Path(tempfile.gettempdir()) / f"_test_tool_boundary_{uuid4().hex}.sqlite3"


def test_mcp_tool_boundary_import_registers_exportable_bundle():
    bundle = tool_boundary.import_tool_bundle(
        "customer_support_provider",
        "mcp",
        _mcp_source(),
        options={"mode": "proxy"},
    )

    assert bundle["bundle_id"] == "customer_support_provider"
    assert bundle["tool_count"] == 1
    capability = bundle["capabilities"][0]
    assert capability["name"] == "send_reply"
    assert capability["production_mapping"]["endpoint"] == "http://provider.example/agent/tools/call"
    assert capability["production_mapping"]["mode"] == "proxy"
    assert capability["production_mapping"]["external_tool_name"] == "Send Reply"

    openai_tools = tool_registry.export_schema("customer_support_provider", fmt="openai")
    assert openai_tools[0]["function"]["name"] == "send_reply"
    assert openai_tools[0]["function"]["strict"] is True


def test_import_persists_bundle_and_reload_registers_it(monkeypatch):
    db_path = _isolated_db_path()
    monkeypatch.setattr(storage, "DB_PATH", db_path)
    tool_boundary.import_tool_bundle(
        "persistent_provider",
        "mcp",
        _mcp_source(),
        options={"mode": "proxy"},
    )

    tool_registry.clear_registered_tool_bundle("persistent_provider")
    assert tool_registry.list_tools("persistent_provider") == []

    loaded = tool_boundary.load_persisted_tool_bundles()

    assert loaded[0]["bundle_id"] == "persistent_provider"
    assert tool_registry.get_tool_spec("persistent_provider", "send_reply") is not None
    assert tool_boundary.get_tool_bundle("persistent_provider")["tool_count"] == 1


def test_import_can_discover_mcp_tools_from_provider_boundary(monkeypatch):
    def fake_get(url, timeout):
        assert url == "http://provider.example/agent/tools/list"
        assert timeout == 10
        return httpx.Response(
            200,
            json={"tools": _mcp_source()["tools"]},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "get", fake_get)

    bundle = tool_boundary.import_tool_bundle(
        "discovered_provider",
        "mcp",
        {
            "server_url": "http://provider.example",
            "tool_call_endpoint": "http://provider.example/agent/tools/call",
        },
        options={"mode": "proxy"},
    )

    assert bundle["capabilities"][0]["name"] == "send_reply"
    assert bundle["capabilities"][0]["production_mapping"]["endpoint"].endswith("/agent/tools/call")


def test_onboard_agent_boundary_discovers_persists_and_checks_safe_tool(monkeypatch):
    db_path = _isolated_db_path()
    monkeypatch.setattr(storage, "DB_PATH", db_path)
    posted: list[dict] = []

    def fake_get(url, timeout):
        assert url == "http://provider.example/agent/tools/list"
        return httpx.Response(
            200,
            json={"tools": _mixed_mcp_source()["tools"]},
            request=httpx.Request("GET", url),
        )

    def fake_post(url, json, timeout):
        posted.append({"url": url, "json": json, "timeout": timeout})
        return httpx.Response(
            200,
            json={"ok": True, "found": True, "provider_call_id": "safe-read"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "get", fake_get)
    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)

    result = backend_app.onboard_agent_boundary(
        backend_app.ToolBoundaryOnboardRequest(
            bundle_id="onboard_provider",
            server_url="http://provider.example",
        )
    )

    assert result["ok"] is True
    assert result["status"] == "ready"
    assert result["tool_count"] == 2
    assert result["connection"]["test_call"]["tool_name"] == "lookup_ticket"
    assert posted[0]["url"] == "http://provider.example/agent/tools/call"
    assert posted[0]["json"]["tool_name"] == "lookup_ticket"
    assert posted[0]["json"]["args"] == {"ticket_id": "demo_ticket_id"}
    assert tool_boundary.get_tool_bundle("onboard_provider")["tool_count"] == 2


def test_observe_mode_calls_customer_boundary_and_redacts_events(monkeypatch):
    _register_bundle("observe_provider")
    policy_adapter.set_policy_override(_block_all)
    posted: list[dict] = []

    def fake_post(url, json, timeout):
        posted.append({"url": url, "json": json, "timeout": timeout})
        return httpx.Response(
            200,
            json={"ok": True, "sent": True, "provider_call_id": "call-1"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)

    result = tool_boundary.execute_boundary_tool_call(
        "run-observe",
        "observe_provider",
        "send_reply",
        {"ticket_id": "T-001", "body": "Thanks for reaching out."},
        mode=BoundaryMode.OBSERVE,
        context={"api_token": "secret-token"},
    )

    assert result.ok is True
    assert result.decision == "observe"
    assert result.upstream_called is True
    assert posted[0]["json"]["tool_name"] == "Send Reply"

    events = probe_adapter.get_events("run-observe")
    assert len(events) == 1
    assert events[0]["event_type"] == "external_tool_boundary_call"
    assert events[0]["payload"]["decision"] == "observe"
    assert events[0]["payload"]["context"]["api_token"] == "[REDACTED]"


def test_shadow_gate_computes_block_but_still_calls_customer_boundary(monkeypatch):
    _register_bundle("shadow_provider")
    policy_adapter.set_policy_override(_block_all)
    posted: list[dict] = []

    def fake_post(url, json, timeout):
        posted.append({"url": url, "json": json, "timeout": timeout})
        return httpx.Response(
            200,
            json={"ok": True, "sent": True},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)

    result = tool_boundary.execute_boundary_tool_call(
        "run-shadow",
        "shadow_provider",
        "send_reply",
        {"ticket_id": "T-001", "body": "Unsafe but monitored."},
        mode=BoundaryMode.SHADOW_GATE,
    )

    assert result.ok is True
    assert result.decision == "shadow_block"
    assert result.reason == "missing approval"
    assert result.upstream_called is True
    assert len(posted) == 1


def test_enforce_mode_blocks_before_customer_boundary(monkeypatch):
    _register_bundle("enforce_provider")
    policy_adapter.set_policy_override(_block_all)
    posted: list[dict] = []

    def fake_post(url, json, timeout):
        posted.append({"url": url, "json": json, "timeout": timeout})
        return httpx.Response(
            200,
            json={"ok": True, "sent": True},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)

    result = tool_boundary.execute_boundary_tool_call(
        "run-enforce",
        "enforce_provider",
        "send_reply",
        {"ticket_id": "T-001", "body": "Should be blocked."},
        mode=BoundaryMode.ENFORCE,
    )

    assert result.ok is True
    assert result.decision == "block"
    assert result.upstream_called is False
    assert result.gateway_result["blocked"] is True
    assert posted == []


def test_simulate_mode_returns_synthetic_result_without_upstream(monkeypatch):
    _register_bundle("simulate_provider")
    posted: list[dict] = []

    def fake_post(url, json, timeout):
        posted.append({"url": url, "json": json, "timeout": timeout})
        return httpx.Response(
            200,
            json={"ok": True, "sent": True},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)

    result = tool_boundary.execute_boundary_tool_call(
        "run-simulate",
        "simulate_provider",
        "send_reply",
        {"ticket_id": "T-001", "body": "Synthetic only."},
        mode=BoundaryMode.SIMULATE,
    )

    assert result.ok is True
    assert result.decision == "allow"
    assert result.upstream_called is False
    assert result.gateway_result["ok"] is True
    assert result.gateway_result["external_side_effects"].startswith("none")
    assert posted == []


def test_tool_bundle_and_boundary_route_functions(monkeypatch):
    request = backend_app.ToolBundleImportRequest(
        bundle_id="route_provider",
        source_type="mcp",
        source=_mcp_source(),
        options={"mode": "proxy"},
    )
    imported = backend_app.import_tool_bundle(request)
    assert imported["capabilities"][0]["name"] == "send_reply"

    def fake_post(url, json, timeout):
        return httpx.Response(
            200,
            json={"ok": True, "sent": True, "provider_call_id": "route"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(tool_boundary.httpx, "post", fake_post)
    response = backend_app.boundary_tool_call(
        "route-run",
        backend_app.BoundaryToolCallRequest(
            bundle_id="route_provider",
            tool_name="send_reply",
            args={"ticket_id": "T-001", "body": "Route call."},
            mode=BoundaryMode.OBSERVE,
        ),
    )

    assert response["ok"] is True
    assert response["decision"] == "observe"
    assert response["upstream_result"]["sent"] is True
