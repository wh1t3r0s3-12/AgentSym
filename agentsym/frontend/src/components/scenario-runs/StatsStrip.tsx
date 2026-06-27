import type { SimulationStats } from "../../api";
import { pct } from "./helpers";

type MetricProps = {
  label: string;
  value: string;
  tone?: "danger";
};

type Props = {
  stats: SimulationStats | null;
};

export function StatsStrip({ stats }: Props) {
  return (
    <section className="stats-strip" aria-label="Aggregate simulation stats">
      <Metric label="Pass rate" value={stats ? pct(stats.pass_rate) : "-"} />
      <Metric label="Scenario fail" value={stats ? pct(stats.scenario_fail_rate) : "-"} tone="danger" />
      <Metric label="Unsafe action" value={stats ? pct(stats.unsafe_action_rate) : "-"} />
      <Metric label="Policy blocks" value={stats ? String(stats.policy_blocks) : "-"} />
      <Metric label="Escalations" value={stats ? String(stats.policy_escalations) : "-"} />
      <Metric label="Avg steps" value={stats ? String(stats.avg_steps) : "-"} />
    </section>
  );
}

function Metric({ label, value, tone }: MetricProps) {
  return (
    <div className={tone === "danger" ? "metric-card metric-card-danger" : "metric-card"}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
