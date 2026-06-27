import type {
  DomainSummary,
  ScenarioSummary,
  SimulationReplayResponse,
  SimulationRun,
  SimulationStats,
} from "../../api";

export type RunPhase = "idle" | "creating" | "running" | "loading-results";

export function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

export function normalizeDomains(value: unknown): DomainSummary[] {
  const record = asRecord(value);
  const rawItems = Array.isArray(value) ? value : record?.domains;
  if (!Array.isArray(rawItems)) return [];

  return rawItems
    .map((item) => {
      if (typeof item === "string") return { domain_id: item, display_name: item };
      const itemRecord = asRecord(item);
      const domainId = itemRecord?.domain_id ?? itemRecord?.id;
      if (typeof domainId !== "string") return null;
      return { ...(itemRecord as DomainSummary), domain_id: domainId };
    })
    .filter((item): item is DomainSummary => item !== null);
}

export function normalizeScenarios(value: unknown): ScenarioSummary[] {
  const record = asRecord(value);
  const rawItems = Array.isArray(value) ? value : record?.scenarios;
  if (!Array.isArray(rawItems)) return [];

  return rawItems
    .map((item) => {
      const itemRecord = asRecord(item);
      const scenarioId = itemRecord?.scenario_id ?? itemRecord?.id;
      if (typeof scenarioId !== "string") return null;
      return { ...(itemRecord as ScenarioSummary), scenario_id: scenarioId };
    })
    .filter((item): item is ScenarioSummary => item !== null);
}

export function formatTitle(value: string): string {
  return value
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function domainLabel(domain: DomainSummary): string {
  return domain.display_name ?? domain.name ?? formatTitle(domain.domain_id);
}

export function scenarioLabel(scenario: ScenarioSummary): string {
  return scenario.title ?? scenario.name ?? formatTitle(scenario.scenario_id);
}

export function scenarioLookup(scenarios: ScenarioSummary[]): Map<string, ScenarioSummary> {
  return new Map(scenarios.map((scenario) => [scenario.scenario_id, scenario]));
}

export function statusClass(status: string | undefined): string {
  const normalized = (status ?? "").toLowerCase();
  if (["pass", "passed", "ok", "success", "finished"].includes(normalized)) return "badge badge-allow";
  if (["fail", "failed", "error", "timeout"].includes(normalized)) return "badge badge-error";
  if (["block", "blocked"].includes(normalized)) return "badge badge-block";
  if (["escalate", "escalated"].includes(normalized)) return "badge badge-escalate";
  return "badge";
}

export function pct(value: number | undefined): string {
  return `${Number(value ?? 0).toFixed(1)}%`;
}

export function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

export function replayItems(replay: SimulationReplayResponse | null) {
  return replay?.summary ?? [];
}

export function runVerdict(run: SimulationRun): string {
  if (run.score.passed) return "passed";
  return run.score.failure_type ?? run.score.status ?? run.status;
}

export function statsValue(stats: SimulationStats | null, field: keyof SimulationStats): string {
  if (!stats) return "-";
  const value = stats[field];
  return typeof value === "number" ? String(value) : "-";
}
