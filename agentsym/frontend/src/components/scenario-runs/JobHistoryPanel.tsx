import type { SimulationJob } from "../../api";
import { formatTitle } from "./helpers";

type Props = {
  jobs: SimulationJob[];
  selectedJobId: string | null;
  loading: boolean;
  onSelect: (jobId: string) => void;
};

export function JobHistoryPanel({ jobs, selectedJobId, loading, onSelect }: Props) {
  return (
    <section className="panel job-history-panel">
      <div className="panel-head">
        <div>
          <h2>Job history</h2>
          <p className="panel-subtitle">Past simulation batches — last selection persisted in session</p>
        </div>
      </div>
      {loading && <p className="muted">Loading jobs…</p>}
      {!loading && jobs.length === 0 && <p className="muted empty">No jobs yet.</p>}
      <ul className="job-history-list">
        {jobs.slice(0, 20).map((job) => (
          <li key={job.id}>
            <button
              type="button"
              className={selectedJobId === job.id ? "job-history-item active" : "job-history-item"}
              onClick={() => onSelect(job.id)}
            >
              <strong>{job.id.slice(0, 10)}…</strong>
              <span>{formatTitle(job.status)}</span>
              <span className="muted">
                {job.completed_runs}/{job.total_runs} · {job.domain_id}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
