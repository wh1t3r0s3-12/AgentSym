from __future__ import annotations

from copy import deepcopy
from typing import Any, Protocol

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
        next_state, result, _policy = execute_tool_call(
            self.run_id,
            self.domain_id,
            tool_name,
            args,
            self.state,
            self.scenario,
        )
        self.state = next_state
        return next_state, result

    def snapshot_state(self) -> dict[str, Any]:
        return deepcopy(self.state)

    def collect_artifacts(self) -> dict[str, Any]:
        return deepcopy(self.artifacts)

    def destroy(self) -> None:
        return None
