import { RunControlBar } from "./scenario-runs/RunControlBar";
import { JobHistoryPanel } from "./scenario-runs/JobHistoryPanel";
import { LiveRunFeed } from "./scenario-runs/LiveRunFeed";
import { RunResultsPanel } from "./scenario-runs/RunResultsPanel";
import { ScenarioSuitePanel } from "./scenario-runs/ScenarioSuitePanel";
import { SelectedRunPanel } from "./scenario-runs/SelectedRunPanel";
import { StatsStrip } from "./scenario-runs/StatsStrip";
import { useScenarioRuns } from "./scenario-runs/useScenarioRuns";
import "./scenario-runs/ScenarioRunner.css";

type Props = {
  deepLink?: { jobId?: string; runId?: string };
};

export default function ScenarioRunner({ deepLink }: Props) {
  const state = useScenarioRuns(deepLink);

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
          {state.health}
        </div>
      </header>

      <RunControlBar
        domains={state.domains}
        domainId={state.domainId}
        domainsLoading={state.domainsLoading}
        scenariosLoading={state.scenariosLoading}
        isBusy={state.isBusy}
        runCount={state.runCount}
        selectedCount={state.selectedScenarioIds.length}
        scenarioCount={state.scenarios.length}
        runPhase={state.runPhase}
        onDomainChange={state.setDomainId}
        onRunCountChange={state.setRunCount}
        onSelectAllScenarios={state.selectAllScenarios}
        onRun={() => void state.runSuite()}
      />

      <Alerts
        domainsError={state.domainsError}
        scenariosError={state.scenariosError}
        runError={state.runError}
        warnings={state.resultWarnings}
      />

      <ScenarioSuitePanel
        scenarios={state.scenarios}
        selectedScenarioIds={state.selectedScenarioIds}
        scenariosLoading={state.scenariosLoading}
        isBusy={state.isBusy}
        onSelectAll={state.selectAllScenarios}
        onClear={() => state.setSelectedScenarioIds([])}
        onToggle={state.toggleScenario}
      />

      <StatsStrip stats={state.stats} />

      {state.isBusy && state.runs.length > 0 && <LiveRunFeed runs={state.runs} />}

      <section className="scenario-workspace">
        <JobHistoryPanel
          jobs={state.jobs}
          selectedJobId={state.job?.id ?? null}
          loading={state.jobsLoading}
          onSelect={(jobId) => void state.selectJob(jobId)}
        />
        <RunResultsPanel
          job={state.job}
          runs={state.runs}
          selectedRun={state.selectedRun}
          scenarioById={state.scenarioById}
          onOpenRun={(run) => void state.openRun(run)}
        />
        <SelectedRunPanel
          run={state.selectedRun}
          scenario={state.selectedScenario}
          replay={state.replay}
          scorecard={state.scorecard}
          domainId={state.domainId}
        />
      </section>
    </div>
  );
}

function Alerts({
  domainsError,
  scenariosError,
  runError,
  warnings,
}: {
  domainsError: string | null;
  scenariosError: string | null;
  runError: string | null;
  warnings: string[];
}) {
  return (
    <>
      {domainsError && <p className="banner error">{domainsError}</p>}
      {scenariosError && <p className="banner error">{scenariosError}</p>}
      {runError && <p className="banner error">{runError}</p>}
      {warnings.map((warning) => (
        <p key={warning} className="banner warning">
          {warning}
        </p>
      ))}
    </>
  );
}
