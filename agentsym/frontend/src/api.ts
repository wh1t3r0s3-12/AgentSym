const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

export type HealthResponse = {
  status: string;
  service: string;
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

export async function fetchDomains(): Promise<DomainSummary[] | { domains?: DomainSummary[] }> {
  return request<DomainSummary[] | { domains?: DomainSummary[] }>("/domains");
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
