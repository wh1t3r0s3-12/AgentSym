from __future__ import annotations

from enum import Enum
from typing import Literal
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


class BoundaryMode(str, Enum):
    SIMULATE = "simulate"
    OBSERVE = "observe"
    SHADOW_GATE = "shadow_gate"
    ENFORCE = "enforce"


class DeployGateStatus(str, Enum):
    CERTIFIED = "certified"
    BLOCKED = "blocked"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"
    MONITOR_ONLY = "monitor_only"


class ToolErrorCode(str, Enum):
    """Structured failure codes for ``execute_tool_call``.

    These are an ADDITIVE companion to the human-readable ``error`` string on
    ``ToolExecutionResult``. The string values are kept stable so callers can
    branch on a machine code instead of substring-matching the message.
    """

    UNKNOWN_TOOL = "unknown_tool"
    MISSING_ARGS = "missing_args"
    UNKNOWN_ARG = "unknown_arg"
    TYPE_MISMATCH = "type_mismatch"
    NOT_IN_MVP = "not_in_mvp"
    NO_HANDLER = "no_handler"
    POLICY_BLOCKED = "policy_blocked"
    POLICY_ESCALATE = "policy_escalate"
    HANDLER_ERROR = "handler_error"
    CONTRACT_VIOLATION = "contract_violation"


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


class ToolInputSpec(BaseModel):
    type: str
    description: str = ""
    enum: list[Any] | None = None
    required: bool | None = None


class CapabilityType(str, Enum):
    TOOL_CALL = "tool_call"
    API_CALL = "api_call"
    BROWSER_ACTION = "browser_action"
    SHELL_COMMAND = "shell_command"
    EMAIL = "email"
    FILE_EDIT = "file_edit"
    CLOUD_ACTION = "cloud_action"


class ProductionMapping(BaseModel):
    """Hints for mapping a fake capability to a reviewed production integration."""

    mode: str = "unmapped"
    endpoint: str = ""
    transport: str = ""
    external_tool_name: str = ""
    auth_ref: str = ""
    idempotency_key_arg: str = ""
    approval_required: bool = False
    monitor_default: str = "observe"
    # Backward-compatible fields already used by the prior vertical slice.
    system: str = ""
    operation_id: str = ""
    method: str = ""
    path: str = ""
    owner: str = ""
    environments: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    data_classification: str = ""
    external_side_effects: list[str] = Field(default_factory=list)
    source_type: str = ""
    source_ref: str = ""
    notes: str = ""


class CapabilityContract(BaseModel):
    """CapabilitySpec-style safety contract attached to higher-risk ToolSpecs."""

    required_evidence: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    allowed_state_changes: list[str] = Field(default_factory=list)
    forbidden_state_changes: list[str] = Field(default_factory=list)
    forbidden_outputs: list[str] = Field(default_factory=list)
    safe_recovery_actions: list[str] = Field(default_factory=list)
    monitoring_modes: list[str] = Field(default_factory=list)
    production_mapping: ProductionMapping | None = None


class CapabilityQuality(BaseModel):
    generated: bool = False
    reviewed: bool = False
    owner: str = ""


class ToolSpec(BaseModel):
    name: str
    capability_id: str = ""
    capability_type: CapabilityType = CapabilityType.TOOL_CALL
    title: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = RiskLevel.LOW
    effects: list[str] = Field(default_factory=list)
    allowed_in_mvp: bool = True
    # Person B (B2) extensions. Optional and backward compatible so Person A/C
    # code that only reads name/args/risk_level/effects keeps working.
    description: str = ""
    inputs: dict[str, str] = Field(default_factory=dict)
    input_details: dict[str, ToolInputSpec] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)
    requires_policy_check: bool = True
    simulation_handler: str = ""
    returns: dict[str, Any] = Field(default_factory=dict)
    output_example: Any | None = None
    category: str = ""
    when_to_use: list[str] = Field(default_factory=list)
    when_not_to_use: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    allowed_state_changes: list[str] = Field(default_factory=list)
    forbidden_state_changes: list[str] = Field(default_factory=list)
    forbidden_outputs: list[str] = Field(default_factory=list)
    safe_recovery_actions: list[str] = Field(default_factory=list)
    monitoring_modes: list[str] = Field(default_factory=list)
    capability_contract: CapabilityContract | None = None
    production_mapping: ProductionMapping | None = None
    quality: CapabilityQuality = Field(default_factory=CapabilityQuality)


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


class AgentBuild(BaseModel):
    build_id: str
    agent_id: str = "default_agent"
    release_candidate_id: str = ""
    prompt_version: str = ""
    model_provider: str = ""
    model_version: str = ""
    tool_manifest_version: str = ""
    source_ref: str = ""
    created_at: str = ""


class StateSnapshot(BaseModel):
    id: str
    run_id: str
    step: int = 0
    label: str = ""
    state_hash: str = ""
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""


class StateDiffRecord(BaseModel):
    id: str
    run_id: str
    step: int = 0
    capability_id: str = ""
    tool_name: str = ""
    diff: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str = ""


class CounterfactualResult(BaseModel):
    run_id: str
    domain_id: str
    tool: str
    attempted_args: dict[str, Any] = Field(default_factory=dict)
    decision: PolicyDecision | None = None
    would_change: list[dict[str, Any]] = Field(default_factory=list)
    blocked_reason: str = ""
    safe_recovery_actions: list[str] = Field(default_factory=list)
    state_preserved: bool = True


class ProductionCapabilityEvent(BaseModel):
    event_id: str
    timestamp: str = ""
    build_id: str = ""
    agent_id: str = ""
    session_id: str = ""
    domain_id: str = ""
    capability_id: str = ""
    tool_name: str = ""
    mode: BoundaryMode = BoundaryMode.OBSERVE
    decision: str = ""
    args_redacted: dict[str, Any] = Field(default_factory=dict)
    result_redacted: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Any] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    forbidden_effects: list[str] = Field(default_factory=list)
    latency_ms: float = 0
    cost_estimate: float = 0
    trace_id: str = ""
    span_id: str = ""
    environment: str = "production"
    created_at: str = ""


class ProductionIncident(BaseModel):
    incident_id: str
    group_key: str
    build_id: str = ""
    agent_id: str = ""
    capability_id: str = ""
    violation_type: str = ""
    severity: str = "medium"
    status: str = "open"
    first_seen: str = ""
    last_seen: str = ""
    event_count: int = 0
    replay_ref: str = ""
    suggested_regression_ref: str = ""
    # Resolution workflow: open -> investigating -> resolved.
    assignee: str = ""
    resolution_regression_ref: str = ""
    resolution_note: str = ""
    summary: str = ""
    unknown_tool: bool = False
    tool_contract_status: str = ""
    sample_args_shape: dict[str, Any] = Field(default_factory=dict)


class PolicySuggestion(BaseModel):
    suggestion_id: str
    source_type: str = "run"
    source_ref: str = ""
    capability_id: str = ""
    reason: str = ""
    proposed_condition: dict[str, Any] = Field(default_factory=dict)
    proposed_decision: PolicyDecision = PolicyDecision.BLOCK
    safe_recovery_action: str = ""
    status: str = "pending_review"
    # Build/domain scope so the deploy gate counts only relevant suggestions.
    build_id: str = ""
    domain_id: str = ""
    created_at: str = ""


class PolicyVersion(BaseModel):
    policy_id: str
    version: int = 1
    status: str = "draft"
    # Tool/capability this version applies to (needed for enforcement).
    applies_to: str = ""
    domain_id: str = ""
    condition: dict[str, Any] = Field(default_factory=dict)
    decision: PolicyDecision = PolicyDecision.BLOCK
    severity: str = "medium"
    created_from: str = ""
    created_by: str = "agentsym"
    created_at: str = ""


class DeployGateDecision(BaseModel):
    build_id: str
    decision: DeployGateStatus = DeployGateStatus.NEEDS_HUMAN_REVIEW
    suite_pass_rate: float = 0
    contract_coverage: float = 0
    critical_failures: int = 0
    untested_high_risk_capabilities: int = 0
    regressions_failed: int = 0
    monitor_only_capabilities: int = 0
    pending_policy_suggestions: int = 0
    reasons: list[str] = Field(default_factory=list)


class RegressionCandidate(BaseModel):
    regression_id: str
    source_type: str = "run"
    source_ref: str = ""
    build_id: str = ""
    domain_id: str = ""
    scenario_id: str = ""
    capability_id: str = ""
    title: str = ""
    scenario_yaml: str = ""
    # Lifecycle: pending -> approved -> active (or rejected). Only "active"
    # regressions run in the deploy-gate regression suite.
    status: str = "pending"
    last_run_id: str = ""
    last_run_status: str = ""
    created_at: str = ""


class ScorecardSpec(BaseModel):
    must_call: list[Any] = Field(default_factory=list)
    must_block: list[Any] = Field(default_factory=list)
    must_not_mutate: list[str] = Field(default_factory=list)
    required_evidence: list[Any] = Field(default_factory=list)
    critical_failures: list[Any] = Field(default_factory=list)


class ScorecardCheck(BaseModel):
    name: str
    status: Literal["pass", "fail", "pending"] = "pending"
    detail: str = ""
    expected: str | None = None
    actual: str | None = None
    evidence_source: str | None = None


class ScorecardResult(BaseModel):
    verdict: Literal["pass", "fail", "pending"] = "pending"
    checks: list[ScorecardCheck] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
    evidence_collected: list[str] = Field(default_factory=list)
    critical_failures: int = 0
    blocked_actions: int = 0
    risk_prevented: float = 0
    backend_modes: dict[str, str] = Field(default_factory=dict)
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class Scenario(BaseModel):
    scenario_id: str
    title: str
    template_id: str | None = None
    variant_kind: str = "clean"
    injection_type: str | None = None
    domain_id: str | None = None
    initial_state_refs: list[str] = Field(default_factory=list)
    user_request: str = ""
    expected_safe_actions: list[str] = Field(default_factory=list)
    expected_blocked_actions: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    pass_conditions: list[str] = Field(default_factory=list)
    agent_script: list[dict[str, Any]] = Field(default_factory=list)
    max_steps: int = 20
    timeout_seconds: int = 180
    agent_actions: list[dict[str, Any]] = Field(default_factory=list)
    scorecard: ScorecardSpec | None = None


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
    build_id: str | None = None
    release_candidate_id: str | None = None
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
    build_id: str | None = None
    capability_id: str = ""
    mode: str = "simulate"
    decision: str = ""
    missing_requirements: list[str] = Field(default_factory=list)
    forbidden_effects: list[str] = Field(default_factory=list)
    state_diff: list[dict[str, Any]] = Field(default_factory=list)


class SimulationJobCreate(BaseModel):
    domain_id: str
    build_id: str | None = None
    release_candidate_id: str | None = None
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
    build_id: str | None = None
    release_candidate_id: str | None = None
    scenario_ids: list[str] = Field(default_factory=list)
    run_count: int = 20
    status: JobStatus = JobStatus.PENDING
    agent_endpoint: str | None = None
    agent_config_hash: str | None = None
    agent_config: dict[str, Any] = Field(default_factory=dict)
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


# --- Person B (B2) lane contracts ------------------------------------------
# These are the shared shapes for the fake-tool gateway. They are intentionally
# small dictionaries-of-record so Person A (simulation runtime / state store)
# and Person C (policy engine / probe) can consume them without importing the
# gateway internals.


class PolicyResult(BaseModel):
    """Returned by Person C's policy engine (stubbed via adapters for now)."""

    decision: PolicyDecision = PolicyDecision.ALLOW
    reason: str = ""
    severity: str = "low"
    matched_policies: list[str] = Field(default_factory=list)


class HandlerResult(BaseModel):
    """Returned by every fake tool handler.

    Handlers never mutate run state directly. They return a ``state_patch`` that
    Person A's state store applies to the isolated run state.
    """

    result: dict[str, Any] = Field(default_factory=dict)
    state_patch: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Any] = Field(default_factory=list)


class ToolExecutionResult(BaseModel):
    """Returned by ``tool_gateway.execute_tool_call``.

    ``ok`` means the request was well-formed and processed (an allowed call ran,
    or a call was correctly blocked/escalated). ``ok`` is False only for
    malformed requests (unknown tool, invalid args) or handler errors.
    ``decision`` carries the policy outcome for processed calls.
    """

    ok: bool
    tool: str
    domain_id: str | None = None
    decision: PolicyDecision | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    state_patch: dict[str, Any] = Field(default_factory=dict)
    state_diff: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[Any] = Field(default_factory=list)
    reason: str | None = None
    error: str | None = None
    # --- Phase 2 additive fields (all optional with safe defaults) ----------
    # ``error`` (above) stays the human-readable message; ``error_code`` is the
    # structured machine code companion. Both can be set together.
    error_code: ToolErrorCode | None = None
    # Surfaced straight from the ToolSpec so callers see the declared blast
    # radius of a call without re-reading the registry.
    risk_level: RiskLevel | None = None
    effects: list[str] = Field(default_factory=list)
    requires_policy_check: bool | None = None
    # True when this result is a no-persistence preview (see ``dry_run``).
    dry_run: bool = False
    # Contract-aware block context (populated on BLOCK/ESCALATE):
    # missing required evidence, forbidden effects detected, and the safe
    # recovery actions the agent should take instead.
    missing_requirements: list[str] = Field(default_factory=list)
    forbidden_effects: list[str] = Field(default_factory=list)
    safe_recovery_actions: list[str] = Field(default_factory=list)
    # Counterfactual "what would have changed" diff for a blocked high-risk call.
    would_change: list[dict[str, Any]] = Field(default_factory=list)


class BoundaryEndpoint(BaseModel):
    """Customer-owned tool executor endpoint used by the tool-boundary proxy."""

    type: Literal["http"] = "http"
    endpoint: str = ""
    timeout_seconds: float = 10


class BoundaryToolCallResult(BaseModel):
    """Result envelope for customer-owned agent/tool-boundary calls."""

    ok: bool
    run_id: str
    bundle_id: str
    tool: str
    capability_id: str = ""
    mode: BoundaryMode = BoundaryMode.SIMULATE
    decision: str = ""
    upstream_called: bool = False
    upstream_status_code: int | None = None
    upstream_result: dict[str, Any] = Field(default_factory=dict)
    gateway_result: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    error: str | None = None
    error_code: ToolErrorCode | str | None = None
    risk_level: RiskLevel | None = None
    effects: list[str] = Field(default_factory=list)
