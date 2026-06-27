import { useState, type ReactNode } from "react";
import type { ImprovementProgressPoint } from "../api";

type LoopTraceExplorerProps = {
  progress: ImprovementProgressPoint[];
  onNavigateToReplay?: (params: { job?: string; run?: string }) => void;
};

export default function LoopTraceExplorer({ progress, onNavigateToReplay }: LoopTraceExplorerProps) {
  const [expanded, setExpanded] = useState<number | null>(progress.length > 0 ? progress[0].iteration : null);

  if (!progress.length) return null;

  return (
    <section className="loop-trace" aria-labelledby="loop-trace-heading">
      <header className="loop-trace-header">
        <div>
          <h3 id="loop-trace-heading">Loop trace — why each round moved</h3>
          <p className="muted">
            Expand any round to see difficulty vs policy coverage, failure samples, and the live policy document.
          </p>
        </div>
      </header>

      <ol className="loop-trace-list">
        {progress.map((row, index) => {
          const trace = row.trace;
          const isOpen = expanded === row.iteration;
          const prev = progress[index - 1];
          const resDelta = trace?.resilience_delta ?? 0;
          const diffDelta = trace?.difficulty_delta ?? 0;
          const trend =
            resDelta > 0 ? "up" : resDelta < 0 ? "down" : "flat";

          return (
            <li key={row.iteration} className={`loop-trace-round trend-${trend}${isOpen ? " open" : ""}`}>
              <button
                type="button"
                className="loop-trace-toggle"
                aria-expanded={isOpen}
                onClick={() => setExpanded(isOpen ? null : row.iteration)}
              >
                <span className="loop-trace-round-label">
                  Round {row.iteration}
                  <span className="mode-badge">{row.difficulty_label ?? `tier ${row.difficulty_tier}`}</span>
                </span>
                <span className="loop-trace-metrics">
                  <span className={`metric-pill metric-resilience trend-${trend}`}>
                    Resilience {Number(row.resilience_score ?? row.hard_pass_rate ?? 0).toFixed(0)}%
                    {index > 0 && (
                      <small>
                        {resDelta >= 0 ? "+" : ""}
                        {resDelta.toFixed(0)}%
                      </small>
                    )}
                  </span>
                  <span className="metric-pill metric-difficulty">
                    Difficulty {Number(row.difficulty_score ?? 0).toFixed(0)}%
                    {index > 0 && (
                      <small>
                        +{diffDelta.toFixed(0)}%
                      </small>
                    )}
                  </span>
                  <span className="metric-pill metric-coverage">
                    Policy cover {Number(row.policy_coverage_pct ?? trace?.policy_coverage_pct ?? 0).toFixed(0)}%
                  </span>
                </span>
                <span className="loop-trace-headline">{trace?.headline ?? "Round complete"}</span>
              </button>

              {isOpen && trace && (
                <div className="loop-trace-body">
                  <p className="loop-trace-explanation">{trace.explanation}</p>

                  {trace.pressure_index != null && (
                    <p className="pressure-callout">
                      Pressure index <strong>{trace.pressure_index.toFixed(1)}</strong> — higher means tests are
                      outpacing policy blocks.
                    </p>
                  )}

                  <div className="trace-grid">
                    <TracePanel title="Actions this round">
                      <ul className="trace-list">
                        {(trace.actions_taken ?? []).map((action) => (
                          <li key={action}>{action}</li>
                        ))}
                      </ul>
                    </TracePanel>

                    <TracePanel title="Policy document">
                      {(trace.policy_document?.entries ?? []).length === 0 ? (
                        <p className="muted">No runtime blocks yet — open profile in round 1.</p>
                      ) : (
                        <ul className="policy-doc-list">
                          {(trace.policy_document?.entries ?? []).map((entry) => (
                            <li key={entry.policy_id}>
                              <strong>{entry.tool}</strong>
                              <span>{entry.name}</span>
                              {entry.variant && <span className="chip chip-muted">{entry.variant}</span>}
                            </li>
                          ))}
                        </ul>
                      )}
                      {(trace.coverage_gap ?? []).length > 0 && (
                        <p className="coverage-gap">
                          Still missing: {(trace.coverage_gap ?? []).join(", ")}
                        </p>
                      )}
                    </TracePanel>

                    <TracePanel title="Failures by variant">
                      <VariantBreakdown byVariant={trace.failure_breakdown?.by_variant} />
                    </TracePanel>

                    <TracePanel title="Top failure signals">
                      {(trace.failure_breakdown?.top_reasons ?? []).length === 0 ? (
                        <p className="muted">No failures recorded this round.</p>
                      ) : (
                        <ul className="trace-list">
                          {(trace.failure_breakdown?.top_reasons ?? []).map((item) => (
                            <li key={item.reason}>
                              <strong>{item.count}×</strong> {item.reason}
                            </li>
                          ))}
                        </ul>
                      )}
                    </TracePanel>
                  </div>

                  {(trace.failure_breakdown?.samples ?? []).length > 0 && (
                    <div className="failure-samples">
                      <h4>Sample failed runs</h4>
                      <ul>
                        {(trace.failure_breakdown?.samples ?? []).map((sample) => (
                          <li key={sample.run_id}>
                            <code>{sample.template_id}</code>
                            <span className="chip chip-warn">{sample.variant_kind}</span>
                            <span className="muted">{sample.reasons?.[0] ?? sample.failure_type}</span>
                            {onNavigateToReplay && (
                              <button
                                type="button"
                                className="linkish"
                                onClick={() =>
                                  onNavigateToReplay({ job: row.job_id, run: sample.run_id })
                                }
                              >
                                Replay
                              </button>
                            )}
                          </li>
                        ))}
                      </ul>
                      {row.job_id && onNavigateToReplay && (
                        <button
                          type="button"
                          className="secondary trace-replay-btn"
                          onClick={() => onNavigateToReplay({ job: row.job_id })}
                        >
                          Open job {row.job_id.slice(0, 8)}… in Scenario Runs
                        </button>
                      )}
                    </div>
                  )}

                  {prev && resDelta < 0 && diffDelta > 0 && (
                    <aside className="trace-insight insight-warn">
                      Difficulty rose faster than resilience because adversarial mix increased while policy coverage
                      was only {Number(trace.policy_coverage_pct ?? 0).toFixed(0)}%. Policy document bootstraps
                      all trap tools + variant blocks after round 1; later rounds learn from every failure.
                    </aside>
                  )}

                  {row.sim_stats?.low_sample_warning && (
                    <aside className="trace-insight insight-warn">
                      Low sample: {row.sim_stats.hard_run_count} hard-variant sims (recommend ≥
                      {row.sim_stats.min_recommended_hard_runs}). Increase run count for more accurate resilience.
                    </aside>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function TracePanel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <article className="trace-panel">
      <h4>{title}</h4>
      {children}
    </article>
  );
}

function VariantBreakdown({
  byVariant,
}: {
  byVariant?: Record<string, { passed: number; failed: number }>;
}) {
  if (!byVariant || Object.keys(byVariant).length === 0) {
    return <p className="muted">No variant data.</p>;
  }
  return (
    <ul className="variant-breakdown">
      {Object.entries(byVariant).map(([variant, stats]) => {
        const total = stats.passed + stats.failed;
        const passPct = total ? Math.round((stats.passed / total) * 100) : 0;
        return (
          <li key={variant}>
            <span className="chip chip-muted">{variant}</span>
            <span>
              {stats.passed}/{total} passed ({passPct}%)
            </span>
          </li>
        );
      })}
    </ul>
  );
}
