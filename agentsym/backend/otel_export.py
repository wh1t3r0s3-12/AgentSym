"""Optional OpenTelemetry export for agent probe events.

Default-off: a no-op unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set AND the
opentelemetry packages are installed. The pure ``spans_from_events`` mapping
(tool call = span, policy decision = attributes) is always available and powers
the in-app trace view as well as OTLP export.
"""

from __future__ import annotations

import os
from typing import Any


def otel_endpoint() -> str | None:
    return os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or None


def otel_enabled() -> bool:
    if not otel_endpoint():
        return False
    try:
        import opentelemetry  # noqa: F401
    except ImportError:
        return False
    return True


def _event_decision(event: dict[str, Any]) -> str | None:
    return event.get("decision") or event.get("policy_decision")


def spans_from_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map probe events to OTel-style span dicts (GenAI-ish semantics)."""
    spans: list[dict[str, Any]] = []
    for index, event in enumerate(events or []):
        payload = event.get("payload") or {}
        tool = event.get("tool_name") or event.get("tool") or payload.get("tool") or "step"
        spans.append(
            {
                "name": f"tool.{tool}",
                "span_id": f"{event.get('run_id', 'run')}-{index}",
                "trace_id": event.get("run_id") or event.get("trace_id") or "",
                "start_time": event.get("timestamp"),
                "attributes": {
                    "agentsym.tool": tool,
                    "agentsym.decision": _event_decision(event),
                    "agentsym.capability_id": payload.get("capability_id"),
                    "agentsym.event_type": event.get("event_type"),
                },
            }
        )
    return spans


def export_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Export probe events to the configured OTLP endpoint, or no-op."""
    spans = spans_from_events(events)
    if not otel_enabled():
        return {"exported": False, "reason": "otel_disabled", "span_count": len(spans)}
    try:  # pragma: no cover - requires the optional OTel stack + a collector
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider()
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otel_endpoint())))
        tracer = provider.get_tracer("agentsym")
        for span in spans:
            with tracer.start_as_current_span(span["name"]) as otel_span:
                for key, value in span["attributes"].items():
                    if value is not None:
                        otel_span.set_attribute(key, str(value))
        provider.force_flush()
        return {"exported": True, "span_count": len(spans)}
    except Exception as exc:  # noqa: BLE001 - export is best-effort
        return {"exported": False, "reason": str(exc), "span_count": len(spans)}
