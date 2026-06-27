import type { DomainSummary } from "../../api";
import { domainLabel, formatTitle, type RunPhase } from "./helpers";

type Props = {
  domains: DomainSummary[];
  domainId: string;
  domainsLoading: boolean;
  scenariosLoading: boolean;
  isBusy: boolean;
  runCount: number;
  selectedCount: number;
  scenarioCount: number;
  runPhase: RunPhase;
  onDomainChange: (domainId: string) => void;
  onRunCountChange: (count: number) => void;
  onSelectAllScenarios: () => void;
  onRun: () => void;
};

export function RunControlBar({
  domains,
  domainId,
  domainsLoading,
  scenariosLoading,
  isBusy,
  runCount,
  selectedCount,
  scenarioCount,
  runPhase,
  onDomainChange,
  onRunCountChange,
  onSelectAllScenarios,
  onRun,
}: Props) {
  return (
    <section className="run-control-bar">
      <label>
        Domain
        <select
          value={domainId}
          disabled={domainsLoading || isBusy}
          onChange={(event) => onDomainChange(event.target.value)}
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
          value={selectedCount === scenarioCount ? "all" : "custom"}
          disabled={!domainId || scenariosLoading || isBusy}
          onChange={(event) => {
            if (event.target.value === "all") onSelectAllScenarios();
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
          onChange={(event) => onRunCountChange(Number(event.target.value))}
        />
      </label>
      <button className="primary" disabled={isBusy || !domainId} onClick={onRun}>
        {isBusy ? `${formatTitle(runPhase)}...` : "Run Scenario Suite"}
      </button>
    </section>
  );
}
