"""Workstream E: OTel span mapping + optional export (#21)."""

from __future__ import annotations

import otel_export


def test_spans_from_events_maps_tool_and_decision():
    events = [
        {
            "run_id": "r1",
            "tool_name": "approve_payment",
            "decision": "block",
            "event_type": "tool_call",
            "payload": {"capability_id": "approve_payment"},
        }
    ]
    spans = otel_export.spans_from_events(events)
    assert len(spans) == 1
    span = spans[0]
    assert span["name"] == "tool.approve_payment"
    assert span["trace_id"] == "r1"
    assert span["attributes"]["agentsym.decision"] == "block"
    assert span["attributes"]["agentsym.capability_id"] == "approve_payment"


def test_export_is_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    result = otel_export.export_events([{"tool_name": "read_invoice"}])
    assert result["exported"] is False
    assert result["reason"] == "otel_disabled"
    assert result["span_count"] == 1


def test_otel_enabled_requires_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert otel_export.otel_enabled() is False
