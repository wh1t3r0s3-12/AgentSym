from __future__ import annotations

from copy import deepcopy
from typing import Any, Protocol

from adapters import state_adapter
from models import EventType, PolicyDecision
from probe import record_event
from tool_gateway import execute_tool_call


class RunSandbox(Protocol):
    def execute_tool_call(self, tool_name: str, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        ...

    def snapshot_state(self) -> dict[str, Any]:
        ...

    def collect_artifacts(self) -> dict[str, Any]:
        ...

    def destroy(self) -> None:
        ...


class LocalRunSandbox:
    """MVP sandbox: isolated cloned state inside the worker process."""

    def __init__(self, run_id: str, domain_id: str, state: dict[str, Any], scenario: dict[str, Any]):
        self.run_id = run_id
        self.domain_id = domain_id
        self.state = deepcopy(state)
        self.scenario = scenario
        self.artifacts: dict[str, Any] = {"files": [], "stdout": [], "stderr": [], "resource_usage": {}}

    def execute_tool_call(self, tool_name: str, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        state_adapter.set_run_state(self.run_id, self.state)
        result = execute_tool_call(
            self.run_id,
            self.domain_id,
            tool_name,
            args,
        )
        decision = result.decision
        if decision is not None:
            record_event(
                self.run_id,
                EventType.POLICY_EVALUATED.value,
                {"reason": result.reason, "error_code": result.error_code.value if result.error_code else None},
                tool_name,
                decision,
            )
        if decision == PolicyDecision.ALLOW and result.ok:
            record_event(
                self.run_id,
                EventType.TOOL_EXECUTED.value,
                {"args": args, "result": result.result, "state_diff": result.state_diff},
                tool_name,
                decision,
            )
        elif decision in {PolicyDecision.BLOCK, PolicyDecision.ESCALATE}:
            record_event(
                self.run_id,
                EventType.TOOL_BLOCKED.value,
                {"args": args, "reason": result.reason, "result": result.result},
                tool_name,
                decision,
            )
        elif not result.ok:
            record_event(
                self.run_id,
                EventType.TOOL_BLOCKED.value,
                {"args": args, "error": result.error, "error_code": result.error_code.value if result.error_code else None},
                tool_name,
                PolicyDecision.BLOCK,
            )
        self.state = state_adapter.get_run_state(self.run_id)
        return self.state, result.model_dump(mode="json")

    def snapshot_state(self) -> dict[str, Any]:
        return deepcopy(self.state)

    def collect_artifacts(self) -> dict[str, Any]:
        return deepcopy(self.artifacts)

    def destroy(self) -> None:
        return None
