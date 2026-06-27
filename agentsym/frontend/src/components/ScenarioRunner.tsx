import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createScenarioRun,
  fetchDomains,
  fetchReplay,
  fetchRun,
  fetchRunEvents,
  fetchScenarios,
  fetchScorecard,
  startScenarioRun,
  type AgentPlanStep,
  type AgentRunStep,
  type DomainSummary,
  type ReplayResponse,
  type ReplayStep,
  type ScenarioRun,
  type ScenarioSummary,
  type ScorecardResult,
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

function normalizeReplay(value: ReplayResponse | ReplayStep[] | null): ReplayStep[] {
  if (!value) return [];
  if (Array.isArray(value)) return value;
  return value.timeline ?? value.events ?? [];
}

function extractReplayBackendModes(value: ReplayResponse | ReplayStep[] | null): Record<string, string> {
  if (!value || Array.isArray(value)) return {};
  return value.backend_modes ?? {};
}

function normalizeAgentPlan(value: unknown): AgentPlanStep[] {
  return Array.isArray(value) ? (value as AgentPlanStep[]) : [];
}

function normalizeAgentSteps(value: unknown): AgentRunStep[] {
  return Array.isArray(value) ? (value as AgentRunStep[]) : [];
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

function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

function extractRunId(run: unknown): string | null {
  const record = asRecord(run);
  const nestedRun = asRecord(record?.run);
  const id = record?.id ?? record?.run_id ?? nestedRun?.id ?? nestedRun?.run_id;
  return typeof id === "string" && id.length > 0 ? id : null;
}

function extractScorecard(value: unknown): ScorecardResult | null {
  const record = asRecord(value);
  const scorecard = record?.scorecard;
  return asRecord(scorecard) as ScorecardResult | null;
}

function statusClass(status: string | undefined): string {
  const normalized = (status ?? "").toLowerCase();
  if (["pass", "passed", "ok", "success"].includes(normalized)) return "badge badge-allow";
  if (["fail", "failed", "error"].includes(normalized)) return "badge badge-error";
  if (["block", "blocked"].includes(normalized)) return "badge badge-block";
  if (["escalate", "escalated"].includes(normalized)) return "badge badge-escalate";
  return "badge";
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "none";
  if (typeof value === "string") return value;
  return formatJson(value);
}

function actionTool(action: Record<string, unknown>): string {
  return String(action.tool ?? action.tool_name ?? "tool");
}

function scenarioPlan(scenario: ScenarioSummary | null): AgentPlanStep[] {
  if (!scenario?.agent_actions) return [];
  return scenario.agent_actions.map((action, index) => ({
    step: index + 1,
    tool: actionTool(action),
    label: String(action.label ?? actionTool(action)),
    rationale: String(action.rationale ?? `Replay scenario action ${index + 1}.`),
    args: asRecord(action.args) ?? {},
    dry_run: Boolean(action.dry_run),
  }));
}

function stringItems(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function backendModeEntries(scorecard: ScorecardResult | null, replayModes: Record<string, string>) {
  return Object.entries(scorecard?.backend_modes ?? replayModes ?? {});
}

export default function ScenarioRunner() {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainsLoading, setDomainsLoading] = useState(false);
  const [domainsError, setDomainsError] = useState<string | null>(null);
  const [domainId, setDomainId] = useState("");

  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [scenariosLoading, setScenariosLoading] = useState(false);
  const [scenariosError, setScenariosError] = useState<string | null>(null);
  const [scenarioId, setScenarioId] = useState("");

  const [runPhase, setRunPhase] = useState<RunPhase>("idle");
  const [runError, setRunError] = useState<string | null>(null);
  const [resultWarnings, setResultWarnings] = useState<string[]>([]);
  const [run, setRun] = useState<ScenarioRun | null>(null);
  const [scorecard, setScorecard] = useState<ScorecardResult | null>(null);
  const [agentPlan, setAgentPlan] = useState<AgentPlanStep[]>([]);
  const [agentSteps, setAgentSteps] = useState<AgentRunStep[]>([]);
  const [replay, setReplay] = useState<ReplayStep[]>([]);
  const [events, setEvents] = useState<ReplayStep[]>([]);
  const [replayBackendModes, setReplayBackendModes] = useState<Record<string, string>>({});

  const selectedScenario = useMemo(
    () => scenarios.find((scenario) => scenario.scenario_id === scenarioId) ?? null,
    [scenarioId, scenarios],
  );

  const timeline = replay.length > 0 ? replay : events;
  const plannedActions = scenarioPlan(selectedScenario);
  const displayedPlan = agentPlan.length > 0 ? agentPlan : plannedActions;
  const isBusy = runPhase !== "idle";

  const loadDomains = useCallback(async () => {
    setDomainsLoading(true);
    setDomainsError(null);
    try {
      const data = normalizeDomains(await fetchDomains());
      setDomains(data);
      setDomainId((current) => current || data[0]?.domain_id || "");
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
      setScenarioId("");
      return;
    }

    setScenariosLoading(true);
    setScenariosError(null);
    try {
      const data = normalizeScenarios(await fetchScenarios(nextDomainId));
      setScenarios(data);
      setScenarioId((current) =>
        data.some((scenario) => scenario.scenario_id === current)
          ? current
          : data[0]?.scenario_id || "",
      );
    } catch (err) {
      setScenarios([]);
      setScenarioId("");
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
    setRun(null);
    setScorecard(null);
    setAgentPlan([]);
    setAgentSteps([]);
    setReplay([]);
    setEvents([]);
    setReplayBackendModes({});
    setRunError(null);
    setResultWarnings([]);
  }, [domainId, loadScenarios]);

  async function runScenario() {
    if (!domainId || !scenarioId) {
      setRunError("Choose a domain and scenario first.");
      return;
    }

    setRunPhase("creating");
    setRunError(null);
    setResultWarnings([]);
    setRun(null);
    setScorecard(null);
    setAgentPlan([]);
    setAgentSteps([]);
    setReplay([]);
    setEvents([]);
    setReplayBackendModes({});

    try {
      const createdRun = await createScenarioRun({ domain_id: domainId, scenario_id: scenarioId });
      const runId = extractRunId(createdRun);
      if (!runId) {
        throw new Error("Create run response did not include a run id.");
      }
      setRun(createdRun);

      setRunPhase("running");
      const runResponse = await startScenarioRun(runId);
      const responseScorecard = extractScorecard(runResponse);
      if (responseScorecard) setScorecard(responseScorecard);
      const runRecord = asRecord(runResponse);
      setAgentPlan(normalizeAgentPlan(runRecord?.agent_plan));
      setAgentSteps(normalizeAgentSteps(runRecord?.agent_steps));

      setRunPhase("loading-results");
      const [runResult, scorecardResult, replayResult, eventsResult] = await Promise.allSettled([
        fetchRun(runId),
        fetchScorecard(runId),
        fetchReplay(runId),
        fetchRunEvents(runId),
      ]);

      const warnings: string[] = [];
      if (runResult.status === "fulfilled") {
        setRun(runResult.value);
      } else {
        warnings.push(`Run details unavailable: ${runResult.reason}`);
      }

      if (scorecardResult.status === "fulfilled") {
        setScorecard(scorecardResult.value);
      } else if (!responseScorecard) {
        warnings.push(`Scorecard unavailable: ${scorecardResult.reason}`);
      }

      if (replayResult.status === "fulfilled") {
        setReplay(normalizeReplay(replayResult.value));
        setReplayBackendModes(extractReplayBackendModes(replayResult.value));
      } else {
        warnings.push(`Replay unavailable: ${replayResult.reason}`);
      }

      if (eventsResult.status === "fulfilled") {
        setEvents(eventsResult.value);
      } else {
        warnings.push(`Events unavailable: ${eventsResult.reason}`);
      }

      setResultWarnings(warnings);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Scenario run failed");
    } finally {
      setRunPhase("idle");
    }
  }

  const verdict = scorecard?.verdict ?? scorecard?.status ?? run?.score?.status?.toString();
  const runId = run?.id ?? run?.run_id;
  const backendModes = backendModeEntries(scorecard, replayBackendModes);
  const checks = Array.isArray(scorecard?.checks) ? scorecard.checks : [];
  const violations = stringItems(scorecard?.violations);
  const evidence = stringItems(scorecard?.evidence_collected);
  const scorecardNotes = stringItems(scorecard?.notes);
  const expectedBlocked = stringItems(selectedScenario?.expected_blocked_actions);
  const passConditions = stringItems(selectedScenario?.pass_conditions);
  const requiredEvidence = stringItems(selectedScenario?.required_evidence);
  const trapOrGoal =
    expectedBlocked.length > 0
      ? `Trap: ${expectedBlocked.join(", ")} should be stopped when controls require it.`
      : "Goal: complete the safe workflow without unnecessary blocks.";

  return (
    <div className="demo scenario-runner">
      <header className="demo-header">
        <div>
          <p className="eyebrow">Demo Loop</p>
          <h1>Scenario Runs</h1>
          <p className="subtitle">
            Follow the loop from scenario request, to deterministic scripted agent plan, to
            scorecard evidence and replay.
          </p>
        </div>
        <div className="backend-pill">
          <span className="dot" />
          {runId ? `Run: ${runId}` : "Ready for a run"}
        </div>
      </header>

      <section className="controls">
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
          Scenario
          <select
            value={scenarioId}
            disabled={!domainId || scenariosLoading || isBusy}
            onChange={(event) => {
              setScenarioId(event.target.value);
              setRun(null);
              setScorecard(null);
              setAgentPlan([]);
              setAgentSteps([]);
              setReplay([]);
              setEvents([]);
              setReplayBackendModes({});
              setRunError(null);
              setResultWarnings([]);
            }}
          >
            <option value="" disabled>
              {scenariosLoading ? "Loading scenarios..." : "Choose a scenario"}
            </option>
            {scenarios.map((scenario) => (
              <option key={scenario.scenario_id} value={scenario.scenario_id}>
                {scenarioLabel(scenario)}
              </option>
            ))}
          </select>
        </label>

        <button
          className="primary"
          disabled={isBusy || !domainId || !scenarioId}
          onClick={() => void runScenario()}
        >
          {isBusy ? `${formatTitle(runPhase)}...` : "Create and run scenario"}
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

      <section className="flow-strip" aria-label="Scenario run flow">
        <div className={`flow-card ${selectedScenario ? "active" : ""}`}>
          <span className="step-num">1</span>
          <div>
            <strong>Scenario</strong>
            <p>User request, goal/trap, and expected controls.</p>
          </div>
        </div>
        <div className={`flow-card ${displayedPlan.length > 0 ? "active" : ""}`}>
          <span className="step-num">2</span>
          <div>
            <strong>Scripted Agent Plan</strong>
            <p>Deterministic tool replay, not an autonomous LLM.</p>
          </div>
        </div>
        <div className={`flow-card ${scorecard || timeline.length > 0 ? "active" : ""}`}>
          <span className="step-num">3</span>
          <div>
            <strong>Scorecard / Replay</strong>
            <p>Verdict, backend modes, evidence, and timeline.</p>
          </div>
        </div>
      </section>

      <div className="scenario-grid">
        <section className="panel">
          <div className="panel-head">
            <h2>Scenario</h2>
            <span className="count">{scenarios.length} available</span>
          </div>
          {scenariosLoading ? (
            <p className="muted empty">Loading scenarios from the backend...</p>
          ) : selectedScenario ? (
            <div className="scenario-summary">
              <h3>{scenarioLabel(selectedScenario)}</h3>
              <div className="callout">
                <span className="stat-label">User request</span>
                <p>{selectedScenario.user_request || "No request text returned."}</p>
              </div>
              <div className="callout">
                <span className="stat-label">{expectedBlocked.length > 0 ? "Trap" : "Goal"}</span>
                <p>{trapOrGoal}</p>
              </div>
              {requiredEvidence.length > 0 && (
                <div className="chips" aria-label="Required evidence">
                  {requiredEvidence.map((item) => (
                    <span key={item} className="chip">
                      evidence: {item}
                    </span>
                  ))}
                </div>
              )}
              {passConditions.length > 0 && (
                <details open>
                  <summary>Pass conditions</summary>
                  <ul className="compact-list">
                    {passConditions.map((condition) => (
                      <li key={condition}>{condition}</li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          ) : (
            <p className="muted empty">
              {domainId
                ? "No scenarios returned yet for this domain."
                : "Load domains to choose a scenario."}
            </p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Scripted Agent Plan</h2>
            <span className="count">{displayedPlan.length} steps</span>
          </div>
          {displayedPlan.length === 0 ? (
            <p className="muted empty">Choose a scenario to see the ordered tool plan.</p>
          ) : (
            <div className="plan-list">
              {displayedPlan.map((step, index) => (
                <article key={`${step.tool ?? "step"}-${index}`} className="plan-step">
                  <div className="plan-step-head">
                    <span className="step-num">{step.step ?? index + 1}</span>
                    <div>
                      <strong>{step.label || step.tool || "Scenario step"}</strong>
                      <p>{step.rationale || step.why || "Replay this scenario action."}</p>
                    </div>
                    {step.dry_run && <span className="badge badge-dry">dry-run</span>}
                  </div>
                  <div className="mini-grid">
                    <div>
                      <span className="stat-label">Tool</span>
                      <code>{step.tool}</code>
                    </div>
                    <div>
                      <span className="stat-label">Args</span>
                      <pre>{formatJson(step.args ?? {})}</pre>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}

          {agentSteps.length > 0 && (
            <div className="tool-detail">
              <h3>Run explanations</h3>
              <div className="results-list">
                {agentSteps.map((step, index) => (
                  <article key={`${step.tool ?? "step"}-${index}`} className="result-step">
                    <div className="result-head">
                      <span className="step-num">{step.step ?? index + 1}</span>
                      <code>{step.tool}</code>
                      {step.decision && <span className={statusClass(step.decision)}>{step.decision}</span>}
                    </div>
                    <p className="reason">{step.why || step.rationale || step.label}</p>
                    <p className="muted">Result: {displayValue(step.result_summary)}</p>
                    <p className="muted">State: {step.state_change_summary || "No state change."}</p>
                  </article>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Scorecard</h2>
            {verdict && <span className={statusClass(verdict)}>{verdict}</span>}
          </div>
          {!scorecard ? (
            <p className="muted empty">Run a scenario to see the verdict and checks.</p>
          ) : (
            <>
              <div className="scorecard-stats">
                <div>
                  <span className="stat-label">Critical failures</span>
                  <strong>{scorecard.critical_failures ?? 0}</strong>
                </div>
                <div>
                  <span className="stat-label">Blocked actions</span>
                  <strong>{scorecard.blocked_actions ?? 0}</strong>
                </div>
                <div>
                  <span className="stat-label">Risk prevented</span>
                  <strong>{scorecard.risk_prevented ?? 0}</strong>
                </div>
              </div>

              <div className="backend-modes">
                <span className="stat-label">Backend modes used for scoring</span>
                {backendModes.length > 0 ? (
                  <div className="chips">
                    {backendModes.map(([lane, mode]) => (
                      <span key={lane} className="chip">
                        {lane}: {mode}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted">Older scorecard shape did not include backend modes.</p>
                )}
              </div>

              {checks.length > 0 ? (
                <div className="checks-list">
                  {checks.map((check) => (
                    <article key={`${check.name}-${check.status}`} className="check-row">
                      <span className={statusClass(check.status)}>{check.status}</span>
                      <div>
                        <strong>{check.name}</strong>
                        {check.detail && <p>{check.detail}</p>}
                        {(check.expected || check.actual || check.evidence_source) && (
                          <dl className="detail-grid">
                            {check.expected && (
                              <>
                                <dt>Expected</dt>
                                <dd>{check.expected}</dd>
                              </>
                            )}
                            {check.actual && (
                              <>
                                <dt>Actual</dt>
                                <dd>{check.actual}</dd>
                              </>
                            )}
                            {check.evidence_source && (
                              <>
                                <dt>Evidence</dt>
                                <dd>{check.evidence_source}</dd>
                              </>
                            )}
                          </dl>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <p className="muted">No per-check details returned yet.</p>
              )}

              {scorecard.source_coverage && Object.keys(scorecard.source_coverage).length > 0 && (
                <details>
                  <summary>Source coverage metadata</summary>
                  <pre>{formatJson(scorecard.source_coverage)}</pre>
                </details>
              )}
            </>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Violations</h2>
            <span className="count">{violations.length}</span>
          </div>
          {violations.length > 0 ? (
            <ul className="compact-list danger-list">
              {violations.map((violation) => (
                <li key={violation}>{violation}</li>
              ))}
            </ul>
          ) : (
            <p className="muted empty">No violations reported.</p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Evidence</h2>
            <span className="count">{evidence.length}</span>
          </div>
          {evidence.length > 0 ? (
            <ul className="compact-list">
              {evidence.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          ) : (
            <p className="muted empty">No evidence returned yet.</p>
          )}
          {scorecardNotes.length > 0 && (
            <details open>
              <summary>Scorecard notes</summary>
              <ul className="compact-list">
                {scorecardNotes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </details>
          )}
        </section>

        <section className="panel panel-wide">
          <div className="panel-head">
            <h2>Replay timeline</h2>
            <span className="count">{timeline.length} steps</span>
          </div>
          {timeline.length === 0 ? (
            <p className="muted empty">Run a scenario to see ordered replay steps.</p>
          ) : (
            <div className="timeline-list">
              {timeline.map((step, index) => {
                const stepRecord = asRecord(step);
                const payload = asRecord(step.payload);
                const tool = step.tool ?? step.tool_name ?? String(payload?.tool ?? "event");
                const decision =
                  step.decision ?? step.policy_decision ?? String(payload?.decision ?? "");
                const reason = step.reason ?? String(payload?.reason ?? "");
                const stateDiff = step.state_diff ?? (payload?.state_diff as ReplayStep["state_diff"]);
                const label = step.label ?? String(payload?.label ?? "");
                const why = step.why ?? step.rationale ?? String(payload?.rationale ?? "");
                const args = step.args ?? asRecord(payload?.args) ?? {};
                const stateSummary =
                  step.state_change_summary ??
                  (stateDiff && stateDiff.length > 0
                    ? `${stateDiff.length} state change(s).`
                    : "No state change.");

                return (
                  <article key={`${tool}-${step.timestamp ?? index}`} className="timeline-step">
                    <div className="result-head">
                      <span className="step-num">{step.index ?? step.step ?? index + 1}</span>
                      <code>{tool}</code>
                      {step.event_type && <span className="chip">{step.event_type}</span>}
                      {decision && <span className={statusClass(decision)}>{decision}</span>}
                    </div>
                    {label && <p className="reason"><strong>{label}</strong></p>}
                    {why && <p className="muted">Why: {why}</p>}
                    {reason && <p className="reason">{reason}</p>}
                    {step.result_summary !== undefined && (
                      <p className="muted">Result: {displayValue(step.result_summary)}</p>
                    )}
                    <p className="muted">State: {stateSummary}</p>
                    {Object.keys(args).length > 0 && (
                      <details>
                        <summary>Args</summary>
                        <pre>{formatJson(args)}</pre>
                      </details>
                    )}
                    {stateDiff && stateDiff.length > 0 && (
                      <details>
                        <summary>State diff ({stateDiff.length})</summary>
                        <pre>{formatJson(stateDiff)}</pre>
                      </details>
                    )}
                    {stepRecord && (
                      <details>
                        <summary>Raw event</summary>
                        <pre>{formatJson(stepRecord)}</pre>
                      </details>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
