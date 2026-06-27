const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

export type HealthResponse = {
  status: string;
  service: string;
};

export type DomainPack = {
  domain_id: string;
  display_name: string;
  scenario_templates?: Scenario[];
  scenarios?: Scenario[];
};

export type Scenario = {
  scenario_id: string;
  title: string;
  user_request: string;
  variant_kind?: string;
};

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

export type ReplayEvent = {
  id: string;
  timestamp: string;
  event_type: string;
  tool_name?: string | null;
  policy_decision?: string | null;
  payload: Record<string, unknown>;
};

export type ReplayResponse = {
  run_id: string;
  events: ReplayEvent[];
  summary: Array<{
    timestamp: string;
    type: string;
    tool?: string | null;
    decision?: string | null;
    label: string;
  }>;
};

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/health`);
  if (!res.ok) {
    throw new Error(`Health check failed: ${res.status}`);
  }
  return res.json();
}

export async function fetchDomains(): Promise<DomainPack[]> {
  return request("/domains");
}

export async function createSimulationJob(input: {
  domain_id: string;
  scenario_ids: string[];
  run_count: number;
  injection_mix: Record<string, number>;
  agent_endpoint?: string | null;
}): Promise<SimulationJob> {
  return request("/simulation-jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function runSimulationJob(jobId: string): Promise<SimulationJob> {
  return request(`/simulation-jobs/${jobId}/run`, { method: "POST" });
}

export async function fetchJobs(): Promise<SimulationJob[]> {
  return request("/simulation-jobs");
}

export async function fetchJobRuns(jobId: string): Promise<SimulationRun[]> {
  return request(`/simulation-jobs/${jobId}/runs`);
}

export async function fetchJobStats(jobId: string): Promise<SimulationStats> {
  return request(`/simulation-jobs/${jobId}/stats`);
}

export async function fetchReplay(runId: string): Promise<ReplayResponse> {
  return request(`/runs/${runId}/replay`);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    throw new Error(`${path} failed: ${res.status}`);
  }
  return res.json();
}
