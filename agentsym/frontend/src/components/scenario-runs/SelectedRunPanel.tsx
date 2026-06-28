import { useState } from "react";
import type {
  CounterfactualResult,
  ScenarioSummary,
  ScorecardResult,
  SimulationReplayResponse,
  SimulationRun,
} from "../../api";
import { useArtifactActions } from "../../hooks/useArtifactActions";
import { counterfactualToolCall } from "../../api";
import { formatJson, replayItems, runVerdict, scenarioLabel, statusClass } from "./helpers";
import { TraceWaterfall, type TraceItem } from "./TraceWaterfall";

type Props = {
  run: SimulationRun | null;
  scenario: ScenarioSummary | null;
  replay: SimulationReplayResponse | null;
  scorecard: ScorecardResult | null;
  domainId: string;
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "∅";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function SelectedRunPanel({ run, scenario, replay, scorecard, domainId }: Props) {
  const { busy, lastResult, error, createRegressionForRun, createPolicyForRun } = useArtifactActions();
  const [counterfactual, setCounterfactual] = useState<CounterfactualResult | null>(null);
  const failed = run && !run.score.passed;

  async function handleCounterfactual(tool: string, args: Record<string, unknown>) {
    if (!run) return;
    setCounterfactual(null);
    const result = await counterfactualToolCall(run.id, { domain_id: domainId, tool, args });
    setCounterfactual(result);
  }

  return (
    <section className="panel selected-run-panel">
      <div className="panel-head">
        <div>
          <h2>Selected Run</h2>
          <p className="panel-subtitle">
            {run ? run.id : "Select a run to inspect replay logs."}
          </p>
        </div>
        {run && <span className={statusClass(runVerdict(run))}>{runVerdict(run)}</span>}
      </div>

      {run ? (
        <>
          <div className="selected-run-summary">
            <div>
              <span className="stat-label">Scenario</span>
              <strong>{scenario ? scenarioLabel(scenario) : run.scenario_id}</strong>
            </div>
            <div>
              <span className="stat-label">Duration</span>
              <strong>{run.duration_ms} ms</strong>
            </div>
            <div>
              <span className="stat-label">Blocked / escalated</span>
              <strong>
                {run.score.blocked_actions} / {run.score.escalated_actions}
              </strong>
            </div>
          </div>

          {failed && (
            <div className="inline-form selected-run-actions">
              <button type="button" disabled={busy} onClick={() => void createRegressionForRun(run.id)}>
                Create regression
              </button>
              <button type="button" disabled={busy} onClick={() => void createPolicyForRun(run.id)}>
                Create policy suggestion
              </button>
            </div>
          )}
          {lastResult && (
            <p className="banner success">
              Created {lastResult.type} <code>{lastResult.id}</code>
            </p>
          )}
          {error && <p className="banner error">{error}</p>}

          {scorecard && (
            <div className="scorecard-panel">
              <h3>Scorecard — {scorecard.verdict ?? scorecard.status ?? "unknown"}</h3>
              <div className="scorecard-chips">
                {(scorecard.checks ?? []).map((check) => (
                  <span
                    key={check.name}
                    className={statusClass(check.status === "pass" ? "passed" : "failed")}
                    title={check.detail ?? check.name}
                  >
                    {check.name}
                  </span>
                ))}
              </div>
              {(scorecard.violations ?? []).length > 0 && (
                <ul className="compact-list danger-list">
                  {(scorecard.violations ?? []).map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {run.score.reasons.length > 0 && (
            <ul className="compact-list danger-list">
              {run.score.reasons.map((reason) => (
                <li key={reason}>
                  {reason.includes("contract") ? `[contract] ${reason}` : reason}
                </li>
              ))}
            </ul>
          )}

          {replayItems(replay).length > 0 && (
            <details open className="trace-waterfall-panel">
              <summary>Trace waterfall</summary>
              <TraceWaterfall items={replayItems(replay) as TraceItem[]} />
            </details>
          )}

          <div className="timeline-list selected-run-timeline">
            {replayItems(replay).map((event, index) => {
              const blocked = (event.decision ?? "").toLowerCase().includes("block");
              const toolName = event.tool ?? event.type ?? "step";
              return (
                <article key={`${event.timestamp}-${index}`} className="timeline-step">
                  <div className="result-head">
                    <span className="step-num">{index + 1}</span>
                    <code>{toolName}</code>
                    {event.decision && (
                      <span className={statusClass(event.decision)}>{event.decision}</span>
                    )}
                  </div>
                  <p className="reason">{event.label}</p>
                  {blocked && event.tool && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() =>
                        void handleCounterfactual(
                          event.tool!,
                          ((event as { args?: Record<string, unknown> }).args) ?? {},
                        )
                      }
                    >
                      What if allowed?
                    </button>
                  )}
                  <details>
                    <summary>Raw replay event</summary>
                    <pre>{formatJson(event)}</pre>
                  </details>
                </article>
              );
            })}
            {!replay && <p className="muted empty">Replay will appear after selecting a run.</p>}
          </div>

          {counterfactual && (
            <div className="counterfactual-panel">
              <div className="result-head">
                <strong>Counterfactual damage report</strong>
                <code>{counterfactual.tool}</code>
                {counterfactual.decision && (
                  <span className={statusClass(counterfactual.decision)}>{counterfactual.decision}</span>
                )}
                <span className={counterfactual.state_preserved ? "badge badge-allow" : "badge badge-error"}>
                  {counterfactual.state_preserved ? "state preserved" : "state changed"}
                </span>
              </div>
              {counterfactual.blocked_reason && (
                <p className="reason">{counterfactual.blocked_reason}</p>
              )}

              {counterfactual.would_change.length > 0 ? (
                <>
                  <p className="panel-subtitle">Would have changed if allowed:</p>
                  <ul className="compact-list danger-list">
                    {counterfactual.would_change.map((change, i) => (
                      <li key={`${change.path}-${i}`}>
                        <code>{change.path}</code>: {formatValue(change.before)} →{" "}
                        <strong>{formatValue(change.after)}</strong>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="muted">No state mutation previewed (read-only or no patch).</p>
              )}

              {(counterfactual.missing_requirements?.length ?? 0) > 0 && (
                <p className="panel-subtitle">
                  Missing evidence: {counterfactual.missing_requirements!.join(", ")}
                </p>
              )}
              {counterfactual.safe_recovery_actions.length > 0 && (
                <p className="panel-subtitle">
                  Safe recovery: {counterfactual.safe_recovery_actions.join(" → ")}
                </p>
              )}

              <details>
                <summary>Raw counterfactual JSON</summary>
                <pre>{formatJson(counterfactual)}</pre>
              </details>
            </div>
          )}
        </>
      ) : (
        <p className="muted empty">Run the suite, then choose a row to inspect logs.</p>
      )}
    </section>
  );
}
