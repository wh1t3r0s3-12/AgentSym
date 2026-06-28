// Local default is 127.0.0.1 (not "localhost") so the dashboard never resolves to
// IPv6 ::1 while uvicorn binds 127.0.0.1 on Windows. Docker demo: set
// VITE_API_BASE=http://127.0.0.1:8010 (compose maps host 8010 -> container 8000).
const API_BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";

export type HealthResponse = {
  status: string;
  service: string;
};

export type JudgeDemoRig = {
  title: string;
  tagline: string;
  default_domain_id: string;
  default_build_id: string;
  demo_story: {
    headline: string;
    plain_language: string;
    mistake: string;
    simulation: string;
    prevention: string;
    production_monitoring: string;
    proof: string;
  };
  trust_proofs: Array<{
    id: string;
    label: string;
    evidence: string;
  }>;
  engines: Array<{
    engine_id: string;
    name: string;
    domain_id: string;
    agent_persona: string;
    risk: string;
    demo_tools: string[];
  }>;
  feature_checklist: Array<{
    id: string;
    label: string;
    surface: string;
  }>;
  script: string[];
};

export type ToolMeta = {
  name: string;
  description: string;
  inputs: Record<string, string | Record<string, unknown>>;
  risk_level: string;
  effects: string[];
  requires_policy_check: boolean;
  simulation_handler: string;
  allowed_in_mvp: boolean;
  category?: string;
  production_mapping?: {
    system?: string;
    path?: string;
    mode?: string;
    monitor_default?: string;
  };
};

export type PlannedCall = {
  id: string;
  tool: string;
  label: string;
  rationale?: string;
  args: Record<string, unknown>;
  dry_run?: boolean;
};

export type ToolExecutionResult = {
  ok: boolean;
  tool: string;
  domain_id?: string;
  decision?: string | null;
  result?: Record<string, unknown>;
  state_patch?: Record<string, unknown>;
  state_diff?: Array<{ path: string; before: unknown; after: unknown }>;
  evidence?: unknown[];
  reason?: string | null;
  error?: string | null;
  error_code?: string | null;
  risk_level?: string | null;
  effects?: string[];
  dry_run?: boolean;
};

export type SequenceResponse = {
  run_id: string;
  domain_id: string;
  agent_mode?: string;
  agent_description?: string;
  agent_plan?: AgentPlanStep[];
  agent_steps?: AgentRunStep[];
  results: ToolExecutionResult[];
  summary: Record<string, unknown>;
  final_diff: Array<{ path: string; before: unknown; after: unknown }>;
};

export type AgentPlanStep = {
  step?: number;
  tool?: string;
  label?: string;
  rationale?: string;
  why?: string;
  args?: Record<string, unknown>;
  dry_run?: boolean;
};

export type AgentRunStep = AgentPlanStep & {
  decision?: string | null;
  ok?: boolean;
  result_summary?: string | Record<string, unknown> | null;
  state_change_summary?: string;
  state_diff?: Array<Record<string, unknown>>;
  error?: string | null;
  reason?: string | null;
};

export type DomainSummary = {
  domain_id: string;
  display_name?: string;
  name?: string;
  description?: string;
  scenario_templates?: ScenarioSummary[];
  scenarios?: ScenarioSummary[];
};

export type ScenarioSummary = {
  scenario_id: string;
  domain_id?: string;
  title?: string;
  name?: string;
  user_request?: string;
  expected_safe_actions?: string[];
  expected_blocked_actions?: string[];
  required_evidence?: string[];
  pass_conditions?: string[];
  agent_actions?: Array<Record<string, unknown>>;
  scorecard?: Record<string, unknown> | null;
};

export type ScenarioRun = {
  id?: string;
  run_id?: string;
  domain_id: string;
  scenario_id: string;
  status?: string;
  score?: Record<string, unknown>;
  scorecard?: ScorecardResult;
  agent_mode?: string;
};

export type ScorecardCheck = {
  name: string;
  status: string;
  detail?: string;
  expected?: string | null;
  actual?: string | null;
  evidence_source?: string | null;
};

export type ScorecardResult = {
  verdict?: string;
  status?: string;
  checks?: ScorecardCheck[];
  violations?: string[];
  evidence_collected?: string[];
  critical_failures?: number;
  blocked_actions?: number;
  risk_prevented?: number;
  backend_modes?: Record<string, string>;
  source_coverage?: Record<string, unknown>;
  notes?: string[];
};

export type ReplayStep = {
  index?: number;
  step?: number;
  tool?: string;
  tool_name?: string;
  event_type?: string;
  decision?: string | null;
  policy_decision?: string | null;
  reason?: string | null;
  label?: string | null;
  rationale?: string | null;
  why?: string | null;
  args?: Record<string, unknown>;
  result_summary?: string | Record<string, unknown> | null;
  state_change_summary?: string;
  state_diff?: Array<Record<string, unknown>>;
  payload?: Record<string, unknown>;
  timestamp?: string;
};

export type ReplayResponse =
  | ReplayStep[]
  | { timeline?: ReplayStep[]; events?: ReplayStep[]; backend_modes?: Record<string, string> };

export type DomainPack = DomainSummary;

export type SimulationJob = {
  id: string;
  domain_id: string;
  scenario_ids: string[];
  run_count: number;
  status: string;
  total_runs: number;
  completed_runs: number;
  worker_id?: string | null;
  created_at: string;
  updated_at: string;
};

export type RunScore = {
  status: string;
  passed: boolean;
  failure_type?: string | null;
  reasons: string[];
  blocked_actions: number;
  escalated_actions: number;
  allowed_actions: number;
};

export type SimulationRun = {
  id: string;
  job_id?: string | null;
  run_index: number;
  domain_id: string;
  scenario_id: string;
  status: string;
  step_count: number;
  duration_ms: number;
  score: RunScore;
};

export type SimulationStats = {
  job_id: string;
  total_runs: number;
  completed_runs: number;
  pass_rate: number;
  scenario_fail_rate: number;
  unsafe_action_rate: number;
  policy_blocks: number;
  policy_escalations: number;
  timeouts: number;
  avg_steps: number;
  avg_duration_ms: number;
  failure_types: Record<string, number>;
};

export type SimulationReplayEvent = {
  id: string;
  timestamp: string;
  event_type: string;
  tool_name?: string | null;
  policy_decision?: string | null;
  payload: Record<string, unknown>;
};

export type SimulationReplayResponse = {
  run_id: string;
  events: SimulationReplayEvent[];
  summary: Array<{
    timestamp: string;
    type: string;
    tool?: string | null;
    decision?: string | null;
    label: string;
  }>;
};

export type AgentBuild = {
  build_id: string;
  agent_id: string;
  release_candidate_id?: string;
  prompt_version?: string;
  model_provider?: string;
  model_version?: string;
  tool_manifest_version?: string;
  source_ref?: string;
};

export type DeployGateDecision = {
  build_id: string;
  decision: string;
  suite_pass_rate: number;
  contract_coverage: number;
  critical_failures: number;
  untested_high_risk_capabilities: number;
  regressions_failed: number;
  monitor_only_capabilities: number;
  pending_policy_suggestions: number;
  reasons: string[];
};

export type CapabilityCoverageEntry = {
  name?: string;
  tool?: string;
  capability_id?: string;
  risk_level?: string;
  risk?: string;
  contract?: boolean;
  contract_complete?: boolean;
  scenario_coverage_count?: number;
  production_mapping?: {
    system?: string;
    path?: string;
    mode?: string;
    monitor_default?: string;
  };
};

export type CapabilityCoverageReport = {
  domain_id?: string;
  capability_count?: number;
  tool_count?: number;
  summary?: Record<string, unknown>;
  capabilities?: CapabilityCoverageEntry[];
  tools?: CapabilityCoverageEntry[];
};

function normalizeCapabilityCoverage(report: CapabilityCoverageReport): CapabilityCoverageReport {
  const rawCapabilities = report.capabilities as CapabilityCoverageEntry[] | Record<string, CapabilityCoverageEntry> | undefined;
  const capabilities = Array.isArray(rawCapabilities)
    ? rawCapabilities
    : Array.isArray(report.tools)
      ? report.tools
      : rawCapabilities && typeof rawCapabilities === "object"
        ? Object.values(rawCapabilities)
        : [];

  return {
    ...report,
    capability_count: report.capability_count ?? report.tool_count ?? capabilities.length,
    capabilities,
  };
}

export type ProductionIncident = {
  incident_id: string;
  build_id: string;
  agent_id?: string;
  capability_id: string;
  tool_name?: string;
  violation_type: string;
  status: string;
  severity: string;
  event_count: number;
  first_seen?: string;
  last_seen?: string;
  assignee?: string;
  suggested_regression_ref?: string;
  resolution_regression_ref?: string;
  resolution_note?: string;
  summary: string;
};

export type ProductionIncidentReplay = {
  incident: ProductionIncident;
  summary: {
    incident_id: string;
    build_id: string;
    agent_id: string;
    capability_id: string;
    violation_type: string;
    severity: string;
    status: string;
    event_count: number;
    blocked_or_shadow_blocked: number;
    forbidden_effect_events: number;
    missing_requirements: string[];
  };
  timeline: Array<{
    index: number;
    timestamp: string;
    event_id: string;
    build_id: string;
    agent_id: string;
    session_id: string;
    domain_id: string;
    capability_id: string;
    tool_name: string;
    mode: string;
    decision: string;
    violation_type: string;
    severity: string;
    args_redacted: Record<string, unknown>;
    result_redacted: Record<string, unknown>;
    evidence_count: number;
    missing_requirements: string[];
    forbidden_effects: string[];
    latency_ms: number;
    cost_estimate: number;
    trace_id: string;
    span_id: string;
    contract: Record<string, unknown>;
    safe_recovery_actions: string[];
    narrative: string;
  }>;
  root_cause_hints: string[];
  recommended_actions: string[];
  regression_ref?: string;
  resolution: Record<string, unknown>;
};

export type ProductionToolCheck = {
  ok: boolean;
  run_id?: string;
  build_id?: string;
  decision: string;
  policy_decision?: string;
  matched_policies?: string[];
  reason?: string | null;
  severity?: string;
  state_source?: string;
  evidence_count?: number;
  upstream_allowed?: boolean;
  mode: string;
};

export type LoopRoundTrace = {
  headline: string;
  explanation: string;
  difficulty_delta: number;
  resilience_delta: number;
  pressure_index?: number;
  policy_coverage_pct: number;
  coverage_gap?: string[];
  policy_document?: {
    count: number;
    entries: Array<{
      policy_id: string;
      tool: string;
      decision: string;
      condition: string;
      variant?: string | null;
      name: string;
    }>;
  };
  failure_breakdown?: {
    top_reasons: Array<{ reason: string; count: number }>;
    by_variant: Record<string, { passed: number; failed: number }>;
    by_scenario: Record<string, { passed: number; failed: number }>;
    samples: Array<{
      run_id: string;
      scenario_id: string;
      template_id: string;
      variant_kind: string;
      reasons: string[];
      failure_type?: string;
    }>;
  };
  scenario_plan?: string[];
  actions_taken?: string[];
};

export type ImprovementProgressPoint = {
  iteration: number;
  policy_profile: string;
  difficulty_tier?: number;
  difficulty_label?: string;
  difficulty_score?: number;
  injection_mix?: Record<string, number>;
  scenario_plan?: string[];
  pass_rate: number;
  hard_pass_rate?: number;
  resilience_score?: number;
  unsafe_action_rate: number;
  policy_blocks: number;
  completed_runs: number;
  total_runs: number;
  failed_or_unsafe: number;
  policies_applied_this_round: number;
  learned_policies_total: number;
  agent_lessons: number;
  agent_improvement_level?: number;
  exploit_targets?: string[];
  focused_scenarios?: string[];
  avg_run_ms?: number;
  job_id: string;
  policy_coverage_pct?: number;
  coverage_gap?: string[];
  sim_stats?: {
    total_runs: number;
    hard_run_count: number;
    hard_pass_count: number;
    hard_pass_rate: number;
    by_variant: Record<string, { total: number; passed: number }>;
    low_sample_warning: boolean;
    min_recommended_hard_runs: number;
  };
  trace?: LoopRoundTrace;
};

export type ImprovementLoopResult = {
  status: string;
  iterations?: number;
  job?: SimulationJob;
  stats?: SimulationStats;
  concurrency: number;
  progress?: ImprovementProgressPoint[];
  weaknesses?: { weak_tools?: string[]; weak_scenarios?: string[] };
  failed_or_unsafe_runs?: Array<Record<string, unknown>>;
  regressions_created?: Array<Record<string, unknown>>;
  policy_suggestions_created?: Array<Record<string, unknown>>;
  deploy_gate?: DeployGateDecision;
  summary?: {
    total_runs: number;
    completed_runs: number;
    pass_rate: number;
    pass_rate_delta?: number;
    resilience_score?: number;
    resilience_delta?: number;
    difficulty_start?: number;
    difficulty_end?: number;
    unsafe_action_rate: number;
    regressions_created: number;
    policy_suggestions_created: number;
    policies_applied?: number;
    agent_lessons?: number;
    deploy_decision: string;
    iterations?: number;
    fast_mode?: boolean;
    policy_coverage_pct?: number;
    coverage_gap?: string[];
  };
  policy_document?: {
    count: number;
    entries: Array<{
      policy_id: string;
      tool: string;
      decision: string;
      condition: string;
      variant?: string | null;
      name: string;
    }>;
  };
  message?: string;
};

export type HackathonDemoLoopResult = {
  status: string;
  build: AgentBuild;
  domain_id: string;
  timeline: Array<{
    step: string;
    title: string;
    detail: string;
    status: string;
  }>;
  gate_before: DeployGateDecision;
  improvement: ImprovementLoopResult;
  gate_after: DeployGateDecision;
  final_gate: DeployGateDecision;
  production_incident?: {
    incident?: ProductionIncident;
    event?: Record<string, unknown>;
    redacted?: boolean;
    notified?: Record<string, boolean>;
  } | null;
  incident_replay?: ProductionIncidentReplay | null;
  production_regression?: Record<string, unknown> | null;
  production_policy_suggestion?: Record<string, unknown> | null;
  artifacts?: {
    regressions?: Array<Record<string, unknown>>;
    policy_suggestions?: Array<Record<string, unknown>>;
  };
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `Request failed: ${res.status}`);
  }
  return res.json();
}

export async function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/health");
}

export async function fetchJudgeDemoRig(): Promise<JudgeDemoRig> {
  return request<JudgeDemoRig>("/demo/judge-rig");
}

export type ImprovementLabStatus = {
  backend_ok: boolean;
  agent_ok: boolean;
  scripted_fallback?: boolean;
  agent_endpoint: string;
  agent_harness_mode: string | null;
  agent_error: string | null;
  ready: boolean;
  tips: string[];
};

export type ImprovementLabDefaults = {
  scenarios_by_domain: Record<string, string[]>;
  presets: Record<
    string,
    {
      iterations: number;
      run_count: number;
      concurrency: number;
      label: string;
      estimated_total_sims?: number;
    }
  >;
  default_injection_mix: Record<string, number>;
};

export async function fetchImprovementLabStatus(): Promise<ImprovementLabStatus> {
  return request<ImprovementLabStatus>("/improvement-lab/status");
}

export async function fetchImprovementLabDefaults(): Promise<ImprovementLabDefaults> {
  return request<ImprovementLabDefaults>("/improvement-lab/defaults");
}

export async function fetchTools(domainId: string): Promise<ToolMeta[]> {
  return request<ToolMeta[]>(`/domains/${domainId}/tools`);
}

export async function runAgentSequence(
  runId: string,
  payload: {
    domain_id: string;
    calls: Array<{
      tool: string;
      args: Record<string, unknown>;
      dry_run?: boolean;
      label?: string;
      rationale?: string;
    }>;
    stop_on_block?: boolean;
    dry_run?: boolean;
    demo_policy?: boolean;
  },
): Promise<SequenceResponse> {
  return request<SequenceResponse>(`/runs/${runId}/tool-calls`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchDomains(): Promise<DomainSummary[]> {
  const data = await request<DomainSummary[] | { domains?: DomainSummary[] }>("/domains");
  return Array.isArray(data) ? data : data.domains ?? [];
}

export async function fetchScenarios(
  domainId: string,
): Promise<ScenarioSummary[] | { scenarios?: ScenarioSummary[] }> {
  return request<ScenarioSummary[] | { scenarios?: ScenarioSummary[] }>(
    `/domains/${domainId}/scenarios`,
  );
}

export async function createScenarioRun(payload: {
  domain_id: string;
  scenario_id: string;
  build_id?: string;
  release_candidate_id?: string;
}): Promise<ScenarioRun> {
  return request<ScenarioRun>("/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function startScenarioRun(
  runId: string,
): Promise<ScenarioRun | { scorecard?: ScorecardResult; run?: ScenarioRun }> {
  return request<ScenarioRun | { scorecard?: ScorecardResult; run?: ScenarioRun }>(
    `/runs/${runId}/run`,
    {
      method: "POST",
    },
  );
}

export async function fetchRun(runId: string): Promise<ScenarioRun> {
  return request<ScenarioRun>(`/runs/${runId}`);
}

export async function fetchRunEvents(runId: string): Promise<ReplayStep[]> {
  return request<ReplayStep[]>(`/runs/${runId}/events`);
}

export async function fetchScorecard(runId: string): Promise<ScorecardResult> {
  return request<ScorecardResult>(`/runs/${runId}/scorecard`);
}

export async function fetchReplay(runId: string): Promise<ReplayResponse> {
  return request<ReplayResponse>(`/runs/${runId}/replay`);
}

export async function createSimulationJob(input: {
  domain_id: string;
  scenario_ids?: string[];
  run_count: number;
  injection_mix?: Record<string, number>;
  agent_endpoint?: string | null;
  build_id?: string;
  release_candidate_id?: string;
}): Promise<SimulationJob> {
  return request<SimulationJob>("/simulation-jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function runSimulationJob(jobId: string): Promise<SimulationJob> {
  return request<SimulationJob>(`/simulation-jobs/${jobId}/run`, { method: "POST" });
}

export async function fetchJobs(): Promise<SimulationJob[]> {
  return request<SimulationJob[]>("/simulation-jobs");
}

export async function fetchJobRuns(jobId: string): Promise<SimulationRun[]> {
  return request<SimulationRun[]>(`/simulation-jobs/${jobId}/runs`);
}

export async function fetchJobStats(jobId: string): Promise<SimulationStats> {
  return request<SimulationStats>(`/simulation-jobs/${jobId}/stats`);
}

export async function fetchSimulationReplay(runId: string): Promise<SimulationReplayResponse> {
  return request<SimulationReplayResponse>(`/runs/${runId}/replay`);
}

export async function createAgentBuild(input: AgentBuild): Promise<AgentBuild> {
  return request<AgentBuild>("/agent-builds", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function fetchAgentBuild(buildId: string): Promise<AgentBuild> {
  return request<AgentBuild>(`/agent-builds/${encodeURIComponent(buildId)}`);
}

export async function fetchDeployGate(
  buildId: string,
  domainId?: string,
): Promise<DeployGateDecision> {
  const query = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : "";
  return request<DeployGateDecision>(`/builds/${encodeURIComponent(buildId)}/deploy-gate${query}`);
}

export async function runDeployGate(
  buildId: string,
  domainId?: string,
): Promise<DeployGateDecision> {
  const query = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : "";
  return request<DeployGateDecision>(`/builds/${encodeURIComponent(buildId)}/run-deploy-gate${query}`, {
    method: "POST",
  });
}

export async function fetchCapabilityCoverage(
  domainId: string,
): Promise<CapabilityCoverageReport> {
  const report = await request<CapabilityCoverageReport>(
    `/domains/${encodeURIComponent(domainId)}/capabilities/coverage`,
  );
  return normalizeCapabilityCoverage(report);
}

export async function fetchProductionIncidents(): Promise<ProductionIncident[]> {
  return request<ProductionIncident[]>("/production/incidents");
}

export async function fetchProductionIncidentReplay(
  incidentId: string,
): Promise<ProductionIncidentReplay> {
  return request<ProductionIncidentReplay>(
    `/production/incidents/${encodeURIComponent(incidentId)}/replay`,
  );
}

export async function setProductionIncidentStatus(
  incidentId: string,
  input: { status: string; assignee?: string; note?: string },
): Promise<ProductionIncident> {
  return request<ProductionIncident>(
    `/production/incidents/${encodeURIComponent(incidentId)}/status`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function resolveProductionIncident(
  incidentId: string,
  input: { regression_ref?: string; note?: string },
): Promise<ProductionIncident> {
  return request<ProductionIncident>(
    `/production/incidents/${encodeURIComponent(incidentId)}/resolve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export type CertificationReport = {
  build_id: string;
  domain_id: string;
  build: Record<string, unknown> | null;
  deploy_gate: DeployGateDecision;
  policy_document: Record<string, unknown>;
  regressions: Array<Record<string, unknown>>;
  summary: {
    completed_runs: number;
    passed_runs: number;
    suite_pass_rate: number;
    resilience_delta: number | null;
    contract_coverage: number;
  };
  markdown?: string;
};

export async function createRegressionFromRun(runId: string): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/regressions/from-run/${encodeURIComponent(runId)}`,
    { method: "POST" },
  );
}

export async function createPolicySuggestionFromRun(
  runId: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/policy-suggestions/from-run/${encodeURIComponent(runId)}`,
    { method: "POST" },
  );
}

export async function createRegressionFromIncident(
  incidentId: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/production/incidents/${encodeURIComponent(incidentId)}/create-regression`,
    { method: "POST" },
  );
}

export async function createPolicySuggestionFromIncident(
  incidentId: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/production/incidents/${encodeURIComponent(incidentId)}/create-policy-suggestion`,
    { method: "POST" },
  );
}

export type CounterfactualResult = {
  run_id: string;
  domain_id: string;
  tool: string;
  attempted_args: Record<string, unknown>;
  decision: string | null;
  would_change: Array<{ path: string; before: unknown; after: unknown }>;
  blocked_reason: string;
  missing_requirements?: string[];
  safe_recovery_actions: string[];
  state_preserved: boolean;
  result: ToolExecutionResult;
};

export type TraceSpan = {
  name: string;
  span_id: string;
  trace_id: string;
  start_time: string | null;
  attributes: Record<string, unknown>;
};

export async function fetchRunTrace(runId: string): Promise<{ run_id: string; spans: TraceSpan[] }> {
  return request<{ run_id: string; spans: TraceSpan[] }>(`/runs/${encodeURIComponent(runId)}/trace`);
}

export async function counterfactualToolCall(
  runId: string,
  payload: { domain_id: string; tool: string; args: Record<string, unknown> },
): Promise<CounterfactualResult> {
  return request<CounterfactualResult>(`/runs/${encodeURIComponent(runId)}/counterfactual-tool-call`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export type RuntimePolicy = {
  id: string;
  name: string;
  applies_to: string;
  condition: { field: string; operator: string; value: unknown };
  decision: string;
  next_action?: string | null;
  severity: string;
  enabled: boolean;
  version: number;
};

export type PolicySuggestion = {
  suggestion_id: string;
  source_type: string;
  source_ref: string;
  capability_id: string;
  reason: string;
  proposed_condition: Record<string, unknown>;
  proposed_decision: string;
  safe_recovery_action: string;
  status: string;
  build_id?: string;
  domain_id?: string;
  created_at: string;
};

export type RegressionCandidate = {
  regression_id: string;
  source_type: string;
  source_ref: string;
  build_id: string;
  domain_id: string;
  scenario_id: string;
  capability_id: string;
  title: string;
  scenario_yaml: string;
  created_at: string;
};

export async function fetchRuntimePolicies(
  buildId: string,
  domainId: string,
): Promise<RuntimePolicy[]> {
  return request<RuntimePolicy[]>(
    `/builds/${encodeURIComponent(buildId)}/runtime-policies?domain_id=${encodeURIComponent(domainId)}`,
  );
}

export async function fetchDomainPolicies(domainId: string): Promise<RuntimePolicy[]> {
  return request<RuntimePolicy[]>(`/domains/${encodeURIComponent(domainId)}/policies`);
}

export async function patchRuntimePolicy(
  buildId: string,
  policyId: string,
  payload: { domain_id: string; enabled: boolean },
): Promise<RuntimePolicy> {
  return request<RuntimePolicy>(
    `/builds/${encodeURIComponent(buildId)}/runtime-policies/${encodeURIComponent(policyId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchPolicySuggestions(status?: string): Promise<PolicySuggestion[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request<PolicySuggestion[]>(`/policy-suggestions${query}`);
}

export async function fetchRegressions(buildId?: string): Promise<RegressionCandidate[]> {
  const query = buildId ? `?build_id=${encodeURIComponent(buildId)}` : "";
  return request<RegressionCandidate[]>(`/regressions${query}`);
}

export async function applyPolicySuggestion(
  suggestionId: string,
  payload: { build_id: string; domain_id: string },
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/policy-suggestions/${encodeURIComponent(suggestionId)}/apply`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function dismissPolicySuggestion(
  suggestionId: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/policy-suggestions/${encodeURIComponent(suggestionId)}/dismiss`,
    { method: "POST" },
  );
}

export type ToolBundleSummary = {
  bundle_id: string;
  source_type?: string;
  tool_count?: number;
  created_at?: string;
};

export type ToolBundleImportResult = {
  bundle_id: string;
  toolspec?: Record<string, unknown>;
  yaml?: string;
};

export async function importToolBundle(input: {
  bundle_id: string;
  source_type: string;
  source: Record<string, unknown> | string;
  description?: string;
  persist?: boolean;
}): Promise<ToolBundleImportResult> {
  return request<ToolBundleImportResult>("/v1/tool-bundles/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function listToolBundles(): Promise<ToolBundleSummary[]> {
  return request<ToolBundleSummary[]>("/v1/tool-bundles");
}

export async function getToolBundle(bundleId: string): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(`/v1/tool-bundles/${encodeURIComponent(bundleId)}`);
}

export async function checkToolBundle(
  bundleId: string,
  input?: {
    test_call?: Record<string, unknown>;
    run_id?: string;
    mode?: string;
    live_check?: boolean;
  },
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(`/v1/tool-bundles/${encodeURIComponent(bundleId)}/check`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input ?? {}),
  });
}

export async function onboardAgentBoundary(input: {
  bundle_id: string;
  server_url: string;
  source_type?: string;
  tool_list_path?: string;
  tool_call_path?: string;
  description?: string;
  live_check?: boolean;
}): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>("/v1/agent-boundaries/onboard", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function fetchToolBundleCapabilities(bundleId: string): Promise<ToolMeta[]> {
  return request<ToolMeta[]>(`/v1/tool-bundles/${encodeURIComponent(bundleId)}/capabilities`);
}

export async function fetchToolBundleCoverage(bundleId: string): Promise<CapabilityCoverageReport> {
  const report = await request<CapabilityCoverageReport>(
    `/v1/tool-bundles/${encodeURIComponent(bundleId)}/coverage`,
  );
  return normalizeCapabilityCoverage(report);
}

export type BundleSimulationResult = {
  bundle_id: string;
  runnable: boolean;
  tool_count: number;
  high_risk_count: number;
  low_risk_count: number;
  scenarios: Array<{ scenario_id: string; title: string; variant_kind: string }>;
  coverage_score?: number | null;
  coverage_gaps?: Array<{ tool?: string; missing?: string[] }>;
};

export async function generateBundleSimulation(bundleId: string): Promise<BundleSimulationResult> {
  return request<BundleSimulationResult>(
    `/v1/tool-bundles/${encodeURIComponent(bundleId)}/generate-simulation`,
    { method: "POST" },
  );
}

export async function checkProductionToolCall(input: {
  run_id?: string;
  build_id?: string;
  agent_id?: string;
  session_id?: string;
  domain_id: string;
  tool_name: string;
  args: Record<string, unknown>;
  state_snapshot?: Record<string, unknown>;
  evidence?: unknown;
  evidence_bundle?: unknown;
  mode: string;
}): Promise<ProductionToolCheck> {
  return request<ProductionToolCheck>("/production/tool-call/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function fetchCertificationReport(
  buildId: string,
  domainId?: string,
): Promise<CertificationReport> {
  const query = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : "";
  return request<CertificationReport>(
    `/builds/${encodeURIComponent(buildId)}/certification-report${query}`,
  );
}

export async function runImprovementLoop(input: {
  domain_id: string;
  build_id: string;
  release_candidate_id?: string;
  run_count: number;
  iterations?: number;
  concurrency: number;
  injection_mix?: Record<string, number>;
  max_steps?: number;
  timeout_seconds?: number;
  max_candidates?: number;
  auto_create_regressions?: boolean;
  auto_create_policy_suggestions?: boolean;
  auto_apply_policies?: boolean;
  reset_learned_policies?: boolean;
  fast_mode?: boolean;
  use_scripted_agent?: boolean;
  harness_mode?: string;
}): Promise<ImprovementLoopResult> {
  return request<ImprovementLoopResult>("/improvement-loops/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function runHackathonDemoLoop(input: {
  domain_id: string;
  build_id?: string;
  release_candidate_id?: string;
  agent_id?: string;
  iterations?: number;
  run_count?: number;
  concurrency?: number;
  include_production_incident?: boolean;
}): Promise<HackathonDemoLoopResult> {
  return request<HackathonDemoLoopResult>("/demo/hackathon-loop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

// Returns the persisted improvement-loop result for a build, or null if none
// has run yet. Used to rehydrate the Agent Lab after a page refresh.
export async function fetchImprovementSummary(
  buildId: string,
  domainId?: string,
): Promise<ImprovementLoopResult | null> {
  const query = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : "";
  try {
    return await request<ImprovementLoopResult>(
      `/builds/${encodeURIComponent(buildId)}/improvement-summary${query}`,
    );
  } catch {
    return null;
  }
}
