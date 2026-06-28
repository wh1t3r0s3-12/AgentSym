import { useMemo, useState, type ReactNode } from "react";
import type { ImprovementProgressPoint } from "../api";

type LoopTraceExplorerProps = {
  progress: ImprovementProgressPoint[];
  onOpenScenarioRuns?: () => void;
};

export default function LoopTraceExplorer({ progress, onOpenScenarioRuns }: LoopTraceExplorerProps) {
  const [selectedRound, setSelectedRound] = useState(progress.at(-1)?.iteration ?? progress[0]?.iteration ?? 1);
  const selected = useMemo(
    () => progress.find((row) => row.iteration === selectedRound) ?? progress.at(-1),
    [progress, selectedRound],
  );

  if (!progress.length || !selected) return null;

  const trace = selected.trace;
  const reasons = trace?.failure_breakdown?.top_reasons ?? [];
  const samples = trace?.failure_breakdown?.samples ?? [];
  const policyCount = trace?.policy_document?.count ?? selected.learned_policies_total ?? 0;
  const selectedTrend = trendFor(selected, progress);

  return (
    <section className="loop-trace" aria-labelledby="loop-trace-heading">
      <div className="loop-trace-header">
        <div>
          <h3 id="loop-trace-heading">Why this decision</h3>
          <p className="muted">Why the gate moved. Pick a round only when you need the evidence.</p>
        </div>
      </div>

      <div className="round-timeline" role="list" aria-label="Simulation rounds">
        {progress.map((row) => {
          const trend = trendFor(row, progress);
          const isSelected = row.iteration === selected.iteration;
          return (
            <button
              key={row.iteration}
              type="button"
              className={`round-marker ${trend} ${isSelected ? "selected" : ""}`}
              onClick={() => setSelectedRound(row.iteration)}
              aria-pressed={isSelected}
            >
              <span>R{row.iteration}</span>
              <strong>{Number(row.resilience_score ?? row.hard_pass_rate ?? 0).toFixed(0)}%</strong>
              <small>{row.difficulty_label ?? `tier ${row.difficulty_tier}`}</small>
            </button>
          );
        })}
      </div>

      <article className={`round-evidence ${selectedTrend}`}>
        <div className="round-evidence-main">
          <span className="mode-badge mode-difficulty">Round {selected.iteration}</span>
          <h4>{trace?.headline ?? "Round complete"}</h4>
          <p>{trace?.explanation ?? "Simulation round completed."}</p>
        </div>

        <div className="round-evidence-metrics">
          <Metric label="Resilience" value={`${Number(selected.resilience_score ?? selected.hard_pass_rate ?? 0).toFixed(0)}%`} />
          <Metric label="Difficulty" value={`${Number(selected.difficulty_score ?? 0).toFixed(0)}%`} />
          <Metric label="Policies" value={String(policyCount)} />
          <Metric label="Sims" value={String(selected.total_runs)} />
        </div>

        <div className="round-evidence-grid">
          <EvidenceGroup title="Focus">
            <ChipList
              items={
                (selected.exploit_targets ?? []).length > 0
                  ? selected.exploit_targets ?? []
                  : selected.scenario_plan ?? trace?.scenario_plan ?? []
              }
              empty="Discovery run"
            />
          </EvidenceGroup>

          <EvidenceGroup title="Failure signals">
            {reasons.length > 0 ? (
              <ul className="compact-list">
                {reasons.slice(0, 3).map((item) => (
                  <li key={item.reason}>
                    <strong>{item.count}x</strong> {item.reason}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No failures recorded.</p>
            )}
          </EvidenceGroup>

          <EvidenceGroup title="Next artifact">
            <ChipList
              items={[
                selected.policies_applied_this_round > 0
                  ? `${selected.policies_applied_this_round} policy blocks`
                  : "",
                samples.length > 0 ? `${samples.length} replay samples` : "",
                (trace?.coverage_gap ?? []).length > 0 ? `${trace?.coverage_gap?.length} coverage gaps` : "",
              ].filter(Boolean)}
              empty="No new artifact"
            />
          </EvidenceGroup>
        </div>

        {samples.length > 0 && onOpenScenarioRuns && (
          <button type="button" className="secondary trace-replay-btn" onClick={onOpenScenarioRuns}>
            Inspect {samples.length} failed replay{samples.length === 1 ? "" : "s"}
          </button>
        )}

        <details className="raw-trace">
          <summary>Raw trace</summary>
          <pre>{JSON.stringify({ round: selected, trace }, null, 2)}</pre>
        </details>
      </article>
    </section>
  );
}

function trendFor(row: ImprovementProgressPoint, progress: ImprovementProgressPoint[]) {
  const index = progress.findIndex((item) => item.iteration === row.iteration);
  const prev = progress[index - 1];
  if (!prev) return "trend-flat";
  const currentScore = row.resilience_score ?? row.hard_pass_rate ?? 0;
  const prevScore = prev.resilience_score ?? prev.hard_pass_rate ?? 0;
  if (currentScore > prevScore) return "trend-up";
  if (currentScore < prevScore) return "trend-down";
  return "trend-flat";
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <span className="round-metric">
      <strong>{value}</strong>
      <small>{label}</small>
    </span>
  );
}

function EvidenceGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="evidence-group">
      <span>{title}</span>
      {children}
    </div>
  );
}

function ChipList({ items, empty }: { items: string[]; empty: string }) {
  const visible = items.filter(Boolean).slice(0, 4);
  if (!visible.length) return <p className="muted">{empty}</p>;
  return (
    <div className="compact-chips">
      {visible.map((item) => (
        <em key={item}>{item.replace(/_/g, " ")}</em>
      ))}
    </div>
  );
}
