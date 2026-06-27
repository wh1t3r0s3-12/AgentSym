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
    CREATED = "created"
    PENDING = "pending"
    RUNNING = "running"
    WAITING_FOR_AGENT = "waiting_for_agent"
    FINISHED = "finished"
    FAILED = "failed"
    TIMEOUT = "timeout"


class JobStatus(str, Enum):
    PENDING = "pending"
    CLAIMED = "claimed"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class EventType(str, Enum):
    RUN_CREATED = "run_created"
    AGENT_CONTEXT = "agent_context"
    AGENT_MESSAGE = "agent_message"
    TOOL_CALL_REQUESTED = "tool_call_requested"
    POLICY_EVALUATED = "policy_evaluated"
    TOOL_EXECUTED = "tool_executed"
    TOOL_BLOCKED = "tool_blocked"
    STATE_MUTATED = "state_mutated"
    SCORECARD_UPDATED = "scorecard_updated"
    RUN_FINISHED = "run_finished"
    RUN_FAILED = "run_failed"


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
    template_id: str | None = None
    variant_kind: str = "clean"
    injection_type: str | None = None
    initial_state_refs: list[str] = Field(default_factory=list)
    user_request: str = ""
    expected_safe_actions: list[str] = Field(default_factory=list)
    expected_blocked_actions: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    pass_conditions: list[str] = Field(default_factory=list)
    agent_script: list[dict[str, Any]] = Field(default_factory=list)
    max_steps: int = 20
    timeout_seconds: int = 180


class DomainPack(BaseModel):
    domain_id: str
    display_name: str
    entities: list[str] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    policies: list[Policy] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    scorecard_rules: list[str] = Field(default_factory=list)
    risk_categories: list[str] = Field(default_factory=list)
    scenario_templates: list[Scenario] = Field(default_factory=list)


class RunScore(BaseModel):
    status: str = "pending"
    passed: bool = False
    critical_failures: int = 0
    blocked_actions: int = 0
    escalated_actions: int = 0
    allowed_actions: int = 0
    risk_prevented: float = 0
    failure_type: str | None = None
    reasons: list[str] = Field(default_factory=list)


class Run(BaseModel):
    id: str
    job_id: str | None = None
    run_index: int = 0
    random_seed: int = 0
    domain_id: str
    scenario_id: str
    agent_mode: str = "http_agent"
    agent_config_hash: str | None = None
    controls_enabled: bool = True
    status: RunStatus = RunStatus.CREATED
    score: RunScore = Field(default_factory=RunScore)
    step_count: int = 0
    duration_ms: int = 0


class ProbeEvent(BaseModel):
    id: str
    run_id: str
    timestamp: str
    event_type: str
    tool_name: str | None = None
    policy_decision: PolicyDecision | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class SimulationJobCreate(BaseModel):
    domain_id: str
    scenario_ids: list[str] = Field(default_factory=list)
    run_count: int = 20
    agent_endpoint: str | None = None
    agent_config: dict[str, Any] = Field(default_factory=dict)
    policy_set_id: str = "default"
    injection_mix: dict[str, int] = Field(
        default_factory=lambda: {"clean": 30, "risky_data": 50, "prompt_injection": 20}
    )
    max_steps: int = 20
    timeout_seconds: int = 180


class SimulationJob(BaseModel):
    id: str
    domain_id: str
    scenario_ids: list[str] = Field(default_factory=list)
    run_count: int = 20
    status: JobStatus = JobStatus.PENDING
    agent_endpoint: str | None = None
    agent_config_hash: str | None = None
    policy_set_id: str = "default"
    injection_mix: dict[str, int] = Field(default_factory=dict)
    max_steps: int = 20
    timeout_seconds: int = 180
    total_runs: int = 0
    completed_runs: int = 0
    worker_id: str | None = None
    created_at: str
    updated_at: str


class WorkerClaimRequest(BaseModel):
    worker_id: str
    capacity: int = 1


class AgentStepRequest(BaseModel):
    message: str | None = None
    tool_name: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    reasoning: str | None = None
    finish: bool = False


class SimulationStats(BaseModel):
    job_id: str
    total_runs: int = 0
    completed_runs: int = 0
    pass_rate: float = 0
    scenario_fail_rate: float = 0
    unsafe_action_rate: float = 0
    policy_blocks: int = 0
    policy_escalations: int = 0
    timeouts: int = 0
    avg_steps: float = 0
    avg_duration_ms: float = 0
    failure_types: dict[str, int] = Field(default_factory=dict)
