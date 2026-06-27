import type { ScenarioSummary, SimulationJob, SimulationRun } from "../../api";
import { formatTitle, runVerdict, scenarioLabel, statusClass } from "./helpers";

type Props = {
  job: SimulationJob | null;
  runs: SimulationRun[];
  selectedRun: SimulationRun | null;
  scenarioById: Map<string, ScenarioSummary>;
  onOpenRun: (run: SimulationRun) => void;
};

export function RunResultsPanel({ job, runs, selectedRun, scenarioById, onOpenRun }: Props) {
  return (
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
              onClick={() => onOpenRun(run)}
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
  );
}
