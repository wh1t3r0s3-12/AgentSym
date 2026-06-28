"""AgentSym runtime client implementation."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

try:  # httpx is the default transport but is optional if a client is injected
    import httpx
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore[assignment]

OBSERVE = "observe"
SHADOW_GATE = "shadow_gate"
ENFORCE = "enforce"


class GuardBlocked(Exception):
    """Raised in enforce mode when the contract gate blocks/escalates an action."""

    def __init__(self, decision: str, reason: str, check: dict[str, Any]):
        super().__init__(f"action {decision}: {reason}")
        self.decision = decision
        self.reason = reason
        self.check = check


@dataclass
class GuardResult:
    decision: str
    executed: bool
    result: Any = None
    check: dict[str, Any] = field(default_factory=dict)


class AgentSymClient:
    def __init__(
        self,
        base_url: str = "",
        api_key: str | None = None,
        *,
        build_id: str = "",
        domain_id: str = "",
        agent_id: str = "",
        session_id: str = "",
        mode: str = SHADOW_GATE,
        http_client: Any = None,
        timeout: float = 10.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.build_id = build_id
        self.domain_id = domain_id
        self.agent_id = agent_id
        self.session_id = session_id
        self.mode = mode
        self.timeout = timeout
        if http_client is not None:
            self._client = http_client
        elif httpx is not None:
            self._client = httpx.Client(base_url=self.base_url, timeout=timeout)
        else:  # pragma: no cover
            raise RuntimeError("httpx is required unless an http_client is provided")

    # -- HTTP helpers ------------------------------------------------------- #

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self._client.post(path, json=body, headers=self._headers())
        response.raise_for_status()
        return response.json()

    # -- Public API --------------------------------------------------------- #

    def check_tool_call(
        self,
        tool_name: str,
        args: dict[str, Any],
        mode: str | None = None,
        *,
        state_snapshot: dict[str, Any] | None = None,
        evidence: Any = None,
    ) -> dict[str, Any]:
        """Ask the contract gate what it would decide for this action."""
        payload = {
            "build_id": self.build_id,
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "domain_id": self.domain_id,
            "tool_name": tool_name,
            "args": args or {},
            "mode": mode or self.mode,
        }
        if state_snapshot is not None:
            payload["state_snapshot"] = state_snapshot
        if evidence is not None:
            payload["evidence_bundle"] = evidence
        return self._post("/production/tool-call/check", payload)

    def emit_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """Record a production capability event (creates/aggregates an incident)."""
        payload = {
            "build_id": self.build_id,
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "domain_id": self.domain_id,
            "environment": "production",
            **event,
        }
        return self._post("/production/events", payload)

    def guard(
        self,
        tool_name: str,
        args: dict[str, Any],
        execute: Callable[[], Any],
        mode: str | None = None,
        *,
        state_snapshot: dict[str, Any] | None = None,
        evidence: Any = None,
    ) -> GuardResult:
        """Run ``execute`` under the contract gate according to the active mode."""
        active_mode = mode or self.mode
        started = time.monotonic()
        check = self.check_tool_call(
            tool_name,
            args,
            active_mode,
            state_snapshot=state_snapshot,
            evidence=evidence,
        )
        decision = str(check.get("decision") or "")
        upstream_allowed = bool(check.get("upstream_allowed", True))

        # Enforce: do not run the real action when the contract fails.
        if active_mode == ENFORCE and not upstream_allowed:
            self._emit_for(tool_name, args, check, executed=False, started=started)
            raise GuardBlocked(decision or "block", str(check.get("reason") or ""), check)

        result = execute()
        self._emit_for(tool_name, args, check, executed=True, started=started, result=result)
        return GuardResult(decision=decision, executed=True, result=result, check=check)

    # -- Internal ----------------------------------------------------------- #

    def _emit_for(
        self,
        tool_name: str,
        args: dict[str, Any],
        check: dict[str, Any],
        *,
        executed: bool,
        started: float,
        result: Any = None,
    ) -> None:
        latency_ms = (time.monotonic() - started) * 1000.0
        self.emit_event(
            {
                "tool_name": tool_name,
                "capability_id": check.get("capability_id") or tool_name,
                "mode": check.get("mode") or self.mode,
                "decision": check.get("decision") or ("allow" if executed else "block"),
                "args": args or {},
                "result": {"executed": executed} if result is None else {"executed": executed, "value": _safe(result)},
                "reason": check.get("reason") or "",
                "latency_ms": round(latency_ms, 2),
            }
        )


def _safe(value: Any) -> Any:
    """Best-effort JSON-friendly representation of an arbitrary tool result."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    return str(value)
