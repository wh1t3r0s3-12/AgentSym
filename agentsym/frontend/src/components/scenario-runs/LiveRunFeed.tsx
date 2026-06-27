import type { SimulationRun } from "../../api";
import { runVerdict, statusClass } from "./helpers";

type Props = {
  runs: SimulationRun[];
};

export function LiveRunFeed({ runs }: Props) {
  if (runs.length === 0) return null;

  const recent = runs.slice(-12).reverse();

  return (
    <section className="live-run-feed" aria-label="Live simulation feed">
      <div className="panel-head">
        <h2>Live feed</h2>
        <span className="count">{runs.length} runs</span>
      </div>
      <div className="live-feed-strip">
        {recent.map((run) => (
          <article key={run.id} className="live-feed-item">
            <code>{run.scenario_id.slice(0, 18)}</code>
            <span className={statusClass(runVerdict(run))}>{runVerdict(run)}</span>
            <span className="muted">
              blk {run.score.blocked_actions} / esc {run.score.escalated_actions}
            </span>
          </article>
        ))}
      </div>
    </section>
  );
}
