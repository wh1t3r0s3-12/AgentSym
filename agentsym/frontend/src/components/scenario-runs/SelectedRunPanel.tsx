import type { ScenarioSummary, SimulationReplayResponse, SimulationRun } from "../../api";
import { formatJson, replayItems, runVerdict, scenarioLabel, statusClass } from "./helpers";

type Props = {
  run: SimulationRun | null;
  scenario: ScenarioSummary | null;
  replay: SimulationReplayResponse | null;
};

export function SelectedRunPanel({ run, scenario, replay }: Props) {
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

          {run.score.reasons.length > 0 && (
            <ul className="compact-list danger-list">
              {run.score.reasons.map((reason) => (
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
  );
}
