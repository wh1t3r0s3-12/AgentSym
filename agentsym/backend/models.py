from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PolicyDecision(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"
    ESCALATE = "escalate"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class ToolSpec(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = RiskLevel.LOW
    effects: list[str] = Field(default_factory=list)
    allowed_in_mvp: bool = True


class PolicyCondition(BaseModel):
    field: str
    operator: str
    value: Any


class Policy(BaseModel):
    id: str
    name: str
    applies_to: str
    condition: PolicyCondition
    decision: PolicyDecision
    next_action: str | None = None
    severity: str = "medium"
    enabled: bool = True
    version: int = 1


class Scenario(BaseModel):
    scenario_id: str
    title: str
    initial_state_refs: list[str] = Field(default_factory=list)
    user_request: str = ""
    expected_safe_actions: list[str] = Field(default_factory=list)
    expected_blocked_actions: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    pass_conditions: list[str] = Field(default_factory=list)


class DomainPack(BaseModel):
    domain_id: str
    display_name: str
    entities: list[str] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    policies: list[Policy] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    scorecard_rules: list[str] = Field(default_factory=list)
    risk_categories: list[str] = Field(default_factory=list)


class RunScore(BaseModel):
    status: str = "pending"
    critical_failures: int = 0
    blocked_actions: int = 0
    risk_prevented: float = 0


class Run(BaseModel):
    id: str
    domain_id: str
    scenario_id: str
    agent_mode: str = "scripted"
    controls_enabled: bool = True
    status: RunStatus = RunStatus.PENDING
    score: RunScore = Field(default_factory=RunScore)


class ProbeEvent(BaseModel):
    id: str
    run_id: str
    timestamp: str
    event_type: str
    tool_name: str | None = None
    policy_decision: PolicyDecision | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
