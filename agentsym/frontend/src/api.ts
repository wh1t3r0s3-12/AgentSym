const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000/api";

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
  capability_id: string;
  tool_name?: string;
  violation_type: string;
  status: string;
  severity: string;
  event_count: number;
  first_seen?: string;
  last_seen?: string;
  summary: string;
  unknown_tool?: boolean;
  tool_contract_status?: string;
  sample_args_shape?: Record<string, unknown>;
};

export type ProductionToolCheck = {
  ok: boolean;
  decision: string;
  policy_decision?: string;
  reason?: string | null;
  upstream_allowed?: boolean;
  mode: string;
};

export type ProductionImportResult = {
  format: string;
  events_imported: number;
  incidents_created: number;
  unknown_tools: string[];
  skipped_observations: number;
  regressions_available: number;
  incident_ids: string[];
};

export type RegressionCandidate = {
  regression_id: string;
  source_type: string;
  source_ref: string;
  build_id: string;
  domain_id: string;
  capability_id: string;
  title: string;
  scenario_yaml: string;
  status: string;
  last_run_id?: string;
  last_run_status?: string;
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
  build_id: string;
  domain_id: string;
};

export type RegressionSuiteResult = {
  build_id: string;
  domain_id?: string | null;
  total: number;
  passed: number;
  failed: number;
  results: Array<{
    regression_id: string;
    passed: boolean;
    run_id: string;
  }>;
};

export type CapabilityPackGenerateResult = {
  pack_id: string;
  generation_mode?: string;
  toolspec?: Record<string, unknown>;
  yaml?: string;
  smart_handlers?: boolean;
  handler_spec?: string | null;
};

export type CustomToolContractResult = {
  domain_id: string;
  tool: Record<string, unknown>;
  yaml: string;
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
  incident_replay?: Record<string, unknown> | null;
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
  agent_endpoint_presets?: Array<{
    id: string;
    label: string;
    url: string;
  }>;
  agent_options?: Array<{
    id: string;
    label: string;
    description: string;
    endpoint: string;
    mode: string;
    healthy?: boolean | null;
    harness_mode?: string | null;
    provider?: string | null;
    service?: string | null;
    error?: string | null;
  }>;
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

export async function importProductionEvents(input: {
  format: string;
  domain_id: string;
  build_id?: string;
  events: Array<Record<string, unknown>>;
}): Promise<ProductionImportResult> {
  return request<ProductionImportResult>("/production/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function generateCapabilityPack(input: {
  domain: string;
  description?: string;
  use_llm?: boolean;
  api_url?: string;
  model?: string;
  max_tools?: number;
  smart_handlers?: boolean;
  write_files?: boolean;
}): Promise<CapabilityPackGenerateResult> {
  return request<CapabilityPackGenerateResult>("/capability-packs/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function addCustomToolContract(input: {
  domain_id: string;
  tool_name: string;
  description?: string;
  inputs?: Record<string, unknown>;
  risk_level?: string;
  effects?: string[];
  requires_policy_check?: boolean;
}): Promise<CustomToolContractResult> {
  return request<CustomToolContractResult>("/production/tool-contracts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function createRegressionFromIncident(
  incidentId: string,
): Promise<RegressionCandidate> {
  return request<RegressionCandidate>(
    `/production/incidents/${encodeURIComponent(incidentId)}/create-regression`,
    { method: "POST" },
  );
}

export async function createPolicySuggestionFromIncident(
  incidentId: string,
): Promise<PolicySuggestion> {
  return request<PolicySuggestion>(
    `/production/incidents/${encodeURIComponent(incidentId)}/create-policy-suggestion`,
    { method: "POST" },
  );
}

export async function activateRegression(regressionId: string): Promise<RegressionCandidate> {
  return request<RegressionCandidate>(`/regressions/${encodeURIComponent(regressionId)}/activate`, {
    method: "POST",
  });
}

export async function rerunRegression(regressionId: string): Promise<RegressionSuiteResult> {
  return request<RegressionSuiteResult>(`/regressions/${encodeURIComponent(regressionId)}/rerun`, {
    method: "POST",
  });
}

export async function runRegressionSuite(
  buildId: string,
  domainId?: string,
): Promise<RegressionSuiteResult> {
  const query = domainId ? `?domain_id=${encodeURIComponent(domainId)}` : "";
  return request<RegressionSuiteResult>(
    `/builds/${encodeURIComponent(buildId)}/run-regression-suite${query}`,
    { method: "POST" },
  );
}

export async function applyPolicySuggestion(
  suggestionId: string,
  input: { build_id: string; domain_id: string },
): Promise<PolicySuggestion> {
  return request<PolicySuggestion>(`/policy-suggestions/${encodeURIComponent(suggestionId)}/apply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function checkProductionToolCall(input: {
  run_id?: string;
  domain_id: string;
  tool_name: string;
  args: Record<string, unknown>;
  mode: string;
}): Promise<ProductionToolCheck> {
  return request<ProductionToolCheck>("/production/tool-call/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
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
  agent_endpoint?: string | null;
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
