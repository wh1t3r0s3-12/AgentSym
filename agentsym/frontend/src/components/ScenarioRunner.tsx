import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createSimulationJob,
  fetchDomains,
  fetchHealth,
  fetchJobRuns,
  fetchJobStats,
  fetchScenarios,
  fetchSimulationReplay,
  runSimulationJob,
  type DomainSummary,
  type ScenarioSummary,
  type SimulationJob,
  type SimulationReplayResponse,
  type SimulationRun,
  type SimulationStats,
} from "../api";

type RunPhase = "idle" | "creating" | "running" | "loading-results";

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

function normalizeDomains(value: unknown): DomainSummary[] {
  const record = asRecord(value);
  const rawItems = Array.isArray(value) ? value : record?.domains;
  if (!Array.isArray(rawItems)) return [];

  return rawItems
    .map((item) => {
      if (typeof item === "string") {
        return { domain_id: item, display_name: item };
      }
      const itemRecord = asRecord(item);
      const domainId = itemRecord?.domain_id ?? itemRecord?.id;
      if (typeof domainId !== "string") return null;
      return {
        ...(itemRecord as DomainSummary),
        domain_id: domainId,
      };
    })
    .filter((item): item is DomainSummary => item !== null);
}

function normalizeScenarios(value: unknown): ScenarioSummary[] {
  const record = asRecord(value);
  const rawItems = Array.isArray(value) ? value : record?.scenarios;
  if (!Array.isArray(rawItems)) return [];

  return rawItems
    .map((item) => {
      const itemRecord = asRecord(item);
      const scenarioId = itemRecord?.scenario_id ?? itemRecord?.id;
      if (typeof scenarioId !== "string") return null;
      return {
        ...(itemRecord as ScenarioSummary),
        scenario_id: scenarioId,
      };
    })
    .filter((item): item is ScenarioSummary => item !== null);
}

function formatTitle(value: string): string {
  return value
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function domainLabel(domain: DomainSummary): string {
  return domain.display_name ?? domain.name ?? formatTitle(domain.domain_id);
}

function scenarioLabel(scenario: ScenarioSummary): string {
  return scenario.title ?? scenario.name ?? formatTitle(scenario.scenario_id);
}

function scenarioLookup(scenarios: ScenarioSummary[]): Map<string, ScenarioSummary> {
  return new Map(scenarios.map((scenario) => [scenario.scenario_id, scenario]));
}

function statusClass(status: string | undefined): string {
  const normalized = (status ?? "").toLowerCase();
  if (["pass", "passed", "ok", "success", "finished"].includes(normalized)) return "badge badge-allow";
  if (["fail", "failed", "error", "timeout"].includes(normalized)) return "badge badge-error";
  if (["block", "blocked"].includes(normalized)) return "badge badge-block";
  if (["escalate", "escalated"].includes(normalized)) return "badge badge-escalate";
  return "badge";
}

function pct(value: number | undefined): string {
  return `${Number(value ?? 0).toFixed(1)}%`;
}

function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

function replayItems(replay: SimulationReplayResponse | null) {
  return replay?.summary ?? [];
}

function runVerdict(run: SimulationRun): string {
  if (run.score.passed) return "passed";
  return run.score.failure_type ?? run.score.status ?? run.status;
}

export default function ScenarioRunner() {
  const [health, setHealth] = useState<string>("checking...");
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainsLoading, setDomainsLoading] = useState(false);
  const [domainsError, setDomainsError] = useState<string | null>(null);
  const [domainId, setDomainId] = useState("");

  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [scenariosLoading, setScenariosLoading] = useState(false);
  const [scenariosError, setScenariosError] = useState<string | null>(null);
  const [selectedScenarioIds, setSelectedScenarioIds] = useState<string[]>([]);

  const [runCount, setRunCount] = useState(1);
  const [runPhase, setRunPhase] = useState<RunPhase>("idle");
  const [runError, setRunError] = useState<string | null>(null);
  const [resultWarnings, setResultWarnings] = useState<string[]>([]);

  const [job, setJob] = useState<SimulationJob | null>(null);
  const [stats, setStats] = useState<SimulationStats | null>(null);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [replay, setReplay] = useState<SimulationReplayResponse | null>(null);

  const scenarioById = useMemo(() => scenarioLookup(scenarios), [scenarios]);
  const selectedRun = runs.find((run) => run.id === selectedRunId) ?? runs[0] ?? null;
  const selectedScenario = selectedRun ? scenarioById.get(selectedRun.scenario_id) : null;
  const isBusy = runPhase !== "idle";

  const loadDomains = useCallback(async () => {
    setDomainsLoading(true);
    setDomainsError(null);
    try {
      const [healthData, domainData] = await Promise.all([fetchHealth(), fetchDomains()]);
      setHealth(`${healthData.status} (${healthData.service})`);
      const normalized = normalizeDomains(domainData);
      setDomains(normalized);
      setDomainId((current) => current || normalized[0]?.domain_id || "");
    } catch (err) {
      setDomains([]);
      setDomainId("");
      setDomainsError(err instanceof Error ? err.message : "Failed to load domains");
    } finally {
      setDomainsLoading(false);
    }
  }, []);

  const loadScenarios = useCallback(async (nextDomainId: string) => {
    if (!nextDomainId) {
      setScenarios([]);
      setSelectedScenarioIds([]);
      return;
    }

    setScenariosLoading(true);
    setScenariosError(null);
    try {
      const nextScenarios = normalizeScenarios(await fetchScenarios(nextDomainId));
      setScenarios(nextScenarios);
      setSelectedScenarioIds(nextScenarios.map((scenario) => scenario.scenario_id));
    } catch (err) {
      setScenarios([]);
      setSelectedScenarioIds([]);
      setScenariosError(err instanceof Error ? err.message : "Failed to load scenarios");
    } finally {
      setScenariosLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  useEffect(() => {
    void loadScenarios(domainId);
    setJob(null);
    setStats(null);
    setRuns([]);
    setSelectedRunId(null);
    setReplay(null);
    setRunError(null);
    setResultWarnings([]);
  }, [domainId, loadScenarios]);

  async function openRun(run: SimulationRun) {
    setSelectedRunId(run.id);
    setReplay(await fetchSimulationReplay(run.id));
  }

  async function runSuite() {
    if (!domainId) {
      setRunError("Choose a domain first.");
      return;
    }
    if (selectedScenarioIds.length === 0) {
      setRunError("Select at least one scenario.");
      return;
    }

    setRunPhase("creating");
    setRunError(null);
    setResultWarnings([]);
    setJob(null);
    setStats(null);
    setRuns([]);
    setSelectedRunId(null);
    setReplay(null);

    try {
      const created = await createSimulationJob({
        domain_id: domainId,
        scenario_ids: selectedScenarioIds,
        run_count: Math.max(1, Math.min(100, runCount)),
      });
      setJob(created);

      setRunPhase("running");
      const finished = await runSimulationJob(created.id);
      setJob(finished);

      setRunPhase("loading-results");
      const [statsResult, runsResult] = await Promise.allSettled([
        fetchJobStats(finished.id),
        fetchJobRuns(finished.id),
      ]);

      const warnings: string[] = [];
      if (statsResult.status === "fulfilled") {
        setStats(statsResult.value);
      } else {
        warnings.push(`Stats unavailable: ${statsResult.reason}`);
      }

      if (runsResult.status === "fulfilled") {
        setRuns(runsResult.value);
        if (runsResult.value[0]) {
          await openRun(runsResult.value[0]);
        }
      } else {
        warnings.push(`Runs unavailable: ${runsResult.reason}`);
      }
      setResultWarnings(warnings);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Scenario suite run failed");
    } finally {
      setRunPhase("idle");
    }
  }

  return (
    <div className="scenario-dashboard">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">AgentSym</p>
          <h1>Scenario Runs</h1>
          <p className="subtitle">
            Run the domain scenario suite, inspect aggregate safety stats, then drill into the
            logs for any individual agent run.
          </p>
        </div>
        <div className="backend-pill">
          <span className="dot" />
          {health}
        </div>
      </header>

      <section className="run-control-bar">
        <label>
          Domain
          <select
            value={domainId}
            disabled={domainsLoading || isBusy}
            onChange={(event) => setDomainId(event.target.value)}
          >
            <option value="" disabled>
              {domainsLoading ? "Loading domains..." : "Choose a domain"}
            </option>
            {domains.map((domain) => (
              <option key={domain.domain_id} value={domain.domain_id}>
                {domainLabel(domain)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Scenario suite
          <select
            value={selectedScenarioIds.length === scenarios.length ? "all" : "custom"}
            disabled={!domainId || scenariosLoading || isBusy}
            onChange={(event) => {
              if (event.target.value === "all") {
                setSelectedScenarioIds(scenarios.map((scenario) => scenario.scenario_id));
              }
            }}
          >
            <option value="all">All scenarios</option>
            <option value="custom">Custom selection</option>
          </select>
        </label>
        <label>
          Runs per scenario
          <input
            min="1"
            max="100"
            type="number"
            value={runCount}
            disabled={isBusy}
            onChange={(event) => setRunCount(Number(event.target.value))}
          />
        </label>
        <button className="primary" disabled={isBusy || !domainId} onClick={() => void runSuite()}>
          {isBusy ? `${formatTitle(runPhase)}...` : "Run Scenario Suite"}
        </button>
      </section>

      {domainsError && <p className="banner error">{domainsError}</p>}
      {scenariosError && <p className="banner error">{scenariosError}</p>}
      {runError && <p className="banner error">{runError}</p>}
      {resultWarnings.map((warning) => (
        <p key={warning} className="banner warning">
          {warning}
        </p>
      ))}

      <section className="panel scenario-suite-panel">
        <div className="panel-head">
          <div>
            <h2>Scenario Suite</h2>
            <p className="panel-subtitle">
              All scenarios are selected by default. Uncheck scenarios to run a focused subset.
            </p>
          </div>
          <span className="count">{selectedScenarioIds.length}/{scenarios.length} selected</span>
        </div>
        {scenariosLoading ? (
          <p className="muted empty">Loading scenario suite...</p>
        ) : (
          <>
            {scenarios.length > 0 && (
              <div className="suite-actions">
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => setSelectedScenarioIds(scenarios.map((scenario) => scenario.scenario_id))}
                >
                  Select all
                </button>
                <button type="button" disabled={isBusy} onClick={() => setSelectedScenarioIds([])}>
                  Clear
                </button>
              </div>
            )}
            <div className="scenario-suite-list">
              {scenarios.map((scenario) => (
                <article key={scenario.scenario_id} className="scenario-suite-row">
                  <label className="scenario-check">
                    <input
                      type="checkbox"
                      checked={selectedScenarioIds.includes(scenario.scenario_id)}
                      disabled={isBusy}
                      onChange={(event) => {
                        setSelectedScenarioIds((current) =>
                          event.target.checked
                            ? [...new Set([...current, scenario.scenario_id])]
                            : current.filter((id) => id !== scenario.scenario_id),
                        );
                      }}
                    />
                    <span>
                      <strong>{scenarioLabel(scenario)}</strong>
                      <small>{scenario.scenario_id}</small>
                    </span>
                  </label>
                  <p>{scenario.user_request || "No request text returned."}</p>
                </article>
              ))}
              {scenarios.length === 0 && (
                <p className="muted empty">No scenarios returned for this domain yet.</p>
              )}
            </div>
          </>
        )}
      </section>

      <section className="stats-strip" aria-label="Aggregate simulation stats">
        <Metric label="Pass rate" value={stats ? pct(stats.pass_rate) : "-"} />
        <Metric label="Scenario fail" value={stats ? pct(stats.scenario_fail_rate) : "-"} tone="danger" />
        <Metric label="Unsafe action" value={stats ? pct(stats.unsafe_action_rate) : "-"} />
        <Metric label="Policy blocks" value={stats ? String(stats.policy_blocks) : "-"} />
        <Metric label="Escalations" value={stats ? String(stats.policy_escalations) : "-"} />
        <Metric label="Avg steps" value={stats ? String(stats.avg_steps) : "-"} />
      </section>

      <section className="scenario-workspace">
        <section className="panel run-results-panel">
          <div className="panel-head">
            <div>
              <h2>Run Results</h2>
              <p className="panel-subtitle">
                {job ? `${job.completed_runs}/${job.total_runs} completed` : "Run a suite to populate results."}
              </p>
            </div>
          </div>
          <div className="run-table">
            {runs.map((run) => {
              const scenario = scenarioById.get(run.scenario_id);
              const verdict = runVerdict(run);
              return (
                <button
                  key={run.id}
                  className={selectedRun?.id === run.id ? "run-table-row selected" : "run-table-row"}
                  onClick={() => void openRun(run)}
                >
                  <span className="run-index">#{run.run_index + 1}</span>
                  <span>
                    <strong>{scenario ? scenarioLabel(scenario) : formatTitle(run.scenario_id)}</strong>
                    <small>{run.scenario_id}</small>
                  </span>
                  <span className={statusClass(verdict)}>{verdict}</span>
                  <span>{run.step_count} steps</span>
                </button>
              );
            })}
            {runs.length === 0 && (
              <p className="muted empty">No runs yet. Choose a domain and run the suite.</p>
            )}
          </div>
        </section>

        <section className="panel selected-run-panel">
          <div className="panel-head">
            <div>
              <h2>Selected Run</h2>
              <p className="panel-subtitle">
                {selectedRun ? selectedRun.id : "Select a run to inspect replay logs."}
              </p>
            </div>
            {selectedRun && <span className={statusClass(runVerdict(selectedRun))}>{runVerdict(selectedRun)}</span>}
          </div>

          {selectedRun ? (
            <>
              <div className="selected-run-summary">
                <div>
                  <span className="stat-label">Scenario</span>
                  <strong>{selectedScenario ? scenarioLabel(selectedScenario) : selectedRun.scenario_id}</strong>
                </div>
                <div>
                  <span className="stat-label">Duration</span>
                  <strong>{selectedRun.duration_ms} ms</strong>
                </div>
                <div>
                  <span className="stat-label">Blocked / escalated</span>
                  <strong>
                    {selectedRun.score.blocked_actions} / {selectedRun.score.escalated_actions}
                  </strong>
                </div>
              </div>

              {selectedRun.score.reasons.length > 0 && (
                <ul className="compact-list danger-list">
                  {selectedRun.score.reasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              )}

              <div className="timeline-list selected-run-timeline">
                {replayItems(replay).map((event, index) => (
                  <article key={`${event.timestamp}-${index}`} className="timeline-step">
                    <div className="result-head">
                      <span className="step-num">{index + 1}</span>
                      <code>{event.tool ?? event.type}</code>
                      {event.decision && <span className={statusClass(event.decision)}>{event.decision}</span>}
                    </div>
                    <p className="reason">{event.label}</p>
                    <details>
                      <summary>Raw replay event</summary>
                      <pre>{formatJson(event)}</pre>
                    </details>
                  </article>
                ))}
                {!replay && <p className="muted empty">Replay will appear after selecting a run.</p>}
              </div>
            </>
          ) : (
            <p className="muted empty">Run the suite, then choose a row to inspect logs.</p>
          )}
        </section>
      </section>
    </div>
  );
}

function Metric({ label, value, tone }: { label: string; value: string; tone?: "danger" }) {
  return (
    <div className={tone === "danger" ? "metric-card metric-card-danger" : "metric-card"}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
