import type { ScenarioSummary } from "../../api";
import { scenarioLabel } from "./helpers";

type Props = {
  scenarios: ScenarioSummary[];
  selectedScenarioIds: string[];
  scenariosLoading: boolean;
  isBusy: boolean;
  onSelectAll: () => void;
  onClear: () => void;
  onToggle: (scenarioId: string, checked: boolean) => void;
};

export function ScenarioSuitePanel({
  scenarios,
  selectedScenarioIds,
  scenariosLoading,
  isBusy,
  onSelectAll,
  onClear,
  onToggle,
}: Props) {
  return (
    <section className="panel scenario-suite-panel">
      <div className="panel-head">
        <div>
          <h2>Scenario Suite</h2>
          <p className="panel-subtitle">
            All scenarios are selected by default. Uncheck scenarios to run a focused subset.
          </p>
        </div>
        <span className="count">
          {selectedScenarioIds.length}/{scenarios.length} selected
        </span>
      </div>
      {scenariosLoading ? (
        <p className="muted empty">Loading scenario suite...</p>
      ) : (
        <>
          {scenarios.length > 0 && (
            <div className="suite-actions">
              <button type="button" disabled={isBusy} onClick={onSelectAll}>
                Select all
              </button>
              <button type="button" disabled={isBusy} onClick={onClear}>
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
                    onChange={(event) => onToggle(scenario.scenario_id, event.target.checked)}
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
  );
}
