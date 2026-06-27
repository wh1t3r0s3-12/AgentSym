import type { ImprovementProgressPoint } from "../api";

type ImprovementChartProps = {
  progress: ImprovementProgressPoint[];
};

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

export default function ImprovementChart({ progress }: ImprovementChartProps) {
  if (!progress.length) {
    return null;
  }

  const width = 560;
  const height = 260;
  const padding = { top: 28, right: 24, bottom: 40, left: 48 };
  const chartWidth = width - padding.left - padding.right;
  const chartHeight = height - padding.top - padding.bottom;
  const maxX = Math.max(progress.length - 1, 1);

  const yFor = (value: number) => padding.top + (1 - clamp(value, 0, 100) / 100) * chartHeight;

  const resiliencePoints = progress.map((point, index) => ({
    x: padding.left + (index / maxX) * chartWidth,
    y: yFor(point.resilience_score ?? point.hard_pass_rate ?? point.pass_rate),
  }));

  const difficultyPoints = progress.map((point, index) => ({
    x: padding.left + (index / maxX) * chartWidth,
    y: yFor(point.difficulty_score ?? 0),
  }));

  const pathFor = (points: { x: number; y: number }[]) =>
    points.map((point, index) => `${index === 0 ? "M" : "L"} ${point.x} ${point.y}`).join(" ");

  const firstResilience = progress[0]?.resilience_score ?? progress[0]?.hard_pass_rate ?? 0;
  const lastResilience = progress[progress.length - 1]?.resilience_score ?? progress[progress.length - 1]?.hard_pass_rate ?? 0;
  const delta = lastResilience - firstResilience;
  const diffStart = progress[0]?.difficulty_score ?? 0;
  const diffEnd = progress[progress.length - 1]?.difficulty_score ?? 0;

  return (
    <div className="improvement-chart">
      <div className="improvement-chart-header">
        <div>
          <p className="eyebrow">Adaptive hardening</p>
          <h3>Harder sims each round — resilience should climb</h3>
          <p className="muted chart-subtitle">
            Purple = difficulty ramp · Green = pass rate on adversarial variants · Agent + policies improve together
          </p>
        </div>
        <div className="improvement-chart-delta" data-positive={delta >= 0}>
          {delta >= 0 ? "+" : ""}
          {delta.toFixed(0)}% resilience
        </div>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Adaptive improvement chart">
        {[0, 25, 50, 75, 100].map((tick) => (
          <g key={tick}>
            <line
              x1={padding.left}
              y1={yFor(tick)}
              x2={width - padding.right}
              y2={yFor(tick)}
              className="chart-grid-line"
            />
            <text x={padding.left - 8} y={yFor(tick) + 4} textAnchor="end" className="chart-axis-label">
              {tick}%
            </text>
          </g>
        ))}
        {progress.map((point, index) => {
          const x = padding.left + (index / maxX) * chartWidth;
          return (
            <text key={point.iteration} x={x} y={height - 12} textAnchor="middle" className="chart-axis-label">
              R{point.iteration}
            </text>
          );
        })}
        <path d={pathFor(difficultyPoints)} className="chart-line chart-line-difficulty" fill="none" />
        <path d={pathFor(resiliencePoints)} className="chart-line chart-line-pass" fill="none" />
        {resiliencePoints.map((point, index) => (
          <circle key={progress[index].iteration} cx={point.x} cy={point.y} r={5} className="chart-point chart-point-pass" />
        ))}
      </svg>
      {progress.some((p) => p.sim_stats?.low_sample_warning) && (
        <p className="chart-sample-warn muted">
          Some rounds had fewer than 20 hard-variant sims — resilience percentages may be noisy. Use Standard or
          Thorough preset for stable metrics.
        </p>
      )}
      <div className="chart-legend">
        <span>
          <i className="legend-swatch legend-pass" /> Resilience (hard variants)
        </span>
        <span>
          <i className="legend-swatch legend-difficulty" /> Difficulty
        </span>
        <span>
          Difficulty {diffStart.toFixed(0)}% → {diffEnd.toFixed(0)}%
        </span>
        <span>
          Hard sims (last round): {progress[progress.length - 1]?.sim_stats?.hard_run_count ?? "—"}
        </span>
        <span>Policy cover: {progress[progress.length - 1]?.policy_coverage_pct?.toFixed(0) ?? "—"}%</span>
        <span>Agent lessons: {progress[progress.length - 1]?.agent_lessons ?? 0}</span>
      </div>
    </div>
  );
}
