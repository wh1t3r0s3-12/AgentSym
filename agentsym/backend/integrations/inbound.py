"""Inbound webhook adapters.

Each adapter converts a vendor webhook payload into the canonical AgentSym
production-event dict accepted by ``production_monitor.ingest_event``.

Convention: the AgentSym runtime SDK embeds a structured ``agentsym`` object in
the vendor event (Sentry ``contexts.agentsym`` / ``extra``, Datadog request body,
PagerDuty ``custom_details``). Adapters read that object first, then fall back to
vendor-native fields (tags, title) so a human-created alert still produces a
usable, if coarser, incident.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, Callable

# Canonical AgentSym fields an adapter may populate.
_CANONICAL_KEYS = (
    "event_id",
    "timestamp",
    "build_id",
    "agent_id",
    "session_id",
    "domain_id",
    "capability_id",
    "tool_name",
    "mode",
    "decision",
    "missing_requirements",
    "forbidden_effects",
    "trace_id",
    "span_id",
    "environment",
)

_LIST_KEYS = ("missing_requirements", "forbidden_effects")


class WebhookError(ValueError):
    """Raised when a webhook payload cannot be parsed."""


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _canonical_from_agentsym(agentsym: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Build a canonical event dict from an embedded ``agentsym`` object."""
    event: dict[str, Any] = dict(defaults)
    for key in _CANONICAL_KEYS:
        if key in agentsym and agentsym[key] not in (None, ""):
            event[key] = agentsym[key]
    for key in _LIST_KEYS:
        if key in agentsym:
            event[key] = _coerce_list(agentsym[key])
    return event


def _parse_tag_list(tags: Any) -> dict[str, str]:
    """Normalize Sentry/Datadog tags (``["k:v"]`` or ``[[k, v]]`` or ``{k: v}``)."""
    out: dict[str, str] = {}
    if isinstance(tags, dict):
        return {str(k): str(v) for k, v in tags.items()}
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, (list, tuple)) and len(tag) == 2:
                out[str(tag[0])] = str(tag[1])
            elif isinstance(tag, str) and ":" in tag:
                key, value = tag.split(":", 1)
                out[key.strip()] = value.strip()
    return out


def _agentsym_from_tags(tags: dict[str, str]) -> dict[str, Any]:
    """Pull AgentSym fields out of flat ``agentsym_*`` tag keys."""
    agentsym: dict[str, Any] = {}
    for key, value in tags.items():
        norm = key.lower()
        if norm.startswith("agentsym_"):
            field = norm[len("agentsym_"):]
            if field in _LIST_KEYS:
                agentsym[field] = [part for part in value.split("|") if part]
            else:
                agentsym[field] = value
        elif norm in {"build", "release"} and "build_id" not in agentsym:
            agentsym["build_id"] = value
    return agentsym


def _first_dict(*candidates: Any) -> dict[str, Any]:
    for candidate in candidates:
        if isinstance(candidate, dict):
            return candidate
    return {}


# --------------------------------------------------------------------------- #
# Vendor adapters
# --------------------------------------------------------------------------- #


def parse_sentry(payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    event = _first_dict(
        payload.get("event"),
        (payload.get("data") or {}).get("event") if isinstance(payload.get("data"), dict) else None,
        payload,
    )
    contexts = event.get("contexts") if isinstance(event.get("contexts"), dict) else {}
    extra = event.get("extra") if isinstance(event.get("extra"), dict) else {}
    tags = _parse_tag_list(event.get("tags"))

    agentsym = _first_dict(
        contexts.get("agentsym"),
        extra.get("agentsym"),
        payload.get("agentsym"),
    )
    if not agentsym:
        agentsym = _agentsym_from_tags(tags)

    defaults = {
        "event_id": event.get("event_id") or payload.get("id"),
        "timestamp": event.get("timestamp") or event.get("datetime") or "",
        "environment": event.get("environment") or "production",
        "decision": "observed_action",
    }
    canonical = _canonical_from_agentsym(agentsym, defaults)
    canonical.setdefault("result", {})["sentry_message"] = event.get("message") or event.get("title") or ""
    return canonical


def parse_datadog(payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    agentsym = _first_dict(payload.get("agentsym"))
    tags = _parse_tag_list(payload.get("tags"))
    if not agentsym:
        agentsym = _agentsym_from_tags(tags)

    defaults = {
        "event_id": str(payload.get("id") or payload.get("alert_id") or ""),
        "timestamp": str(payload.get("date") or payload.get("last_updated") or ""),
        "environment": tags.get("env", "production"),
        "decision": "observed_action",
    }
    canonical = _canonical_from_agentsym(agentsym, defaults)
    canonical.setdefault("result", {})["datadog_title"] = payload.get("title") or payload.get("body") or ""
    return canonical


def parse_pagerduty(payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    event = _first_dict(payload.get("event"), payload)
    data = _first_dict(event.get("data"), event)
    # Events API v2 stores user fields under payload.custom_details.
    payload_block = _first_dict(data.get("payload"), data)
    custom_details = _first_dict(
        payload_block.get("custom_details"),
        data.get("custom_details"),
    )
    agentsym = _first_dict(custom_details.get("agentsym"), custom_details)

    defaults = {
        "event_id": str(data.get("id") or event.get("id") or ""),
        "timestamp": str(event.get("occurred_at") or payload_block.get("timestamp") or ""),
        "environment": "production",
        "decision": "observed_action",
    }
    canonical = _canonical_from_agentsym(agentsym, defaults)
    canonical.setdefault("result", {})["pagerduty_summary"] = (
        payload_block.get("summary") or data.get("title") or ""
    )
    return canonical


_PARSERS: dict[str, Callable[[dict[str, Any], dict[str, str] | None], dict[str, Any]]] = {
    "sentry": parse_sentry,
    "datadog": parse_datadog,
    "pagerduty": parse_pagerduty,
}


def supported_sources() -> list[str]:
    return sorted(_PARSERS)


def verify_signature(source: str, raw_body: bytes, headers: dict[str, str]) -> bool:
    """Best-effort HMAC verification.

    Enabled only when ``AGENTSYM_<SOURCE>_WEBHOOK_SECRET`` is set; otherwise
    returns True (open ingest, suitable for the demo). Compares against the
    common ``X-Signature`` / ``X-Hub-Signature-256`` style headers.
    """
    secret = os.getenv(f"AGENTSYM_{source.upper()}_WEBHOOK_SECRET")
    if not secret:
        return True
    provided = (
        headers.get("x-signature")
        or headers.get("x-hub-signature-256")
        or headers.get("x-pagerduty-signature")
        or ""
    )
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    # Accept "sha256=<hex>" or bare hex, possibly comma-separated (PagerDuty).
    candidates = [part.strip().split("=")[-1] for part in provided.split(",") if part.strip()]
    return any(hmac.compare_digest(expected, candidate) for candidate in candidates)


def parse_webhook(
    source: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Translate a vendor webhook payload into a canonical AgentSym event dict."""
    parser = _PARSERS.get(source.lower())
    if parser is None:
        raise WebhookError(f"unsupported webhook source: {source}")
    canonical = parser(payload, headers or {})
    canonical.setdefault("environment", "production")
    if not canonical.get("build_id"):
        canonical["build_id"] = "unknown-build"
    return canonical
