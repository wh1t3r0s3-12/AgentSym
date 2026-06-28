import { useMemo, useState } from "react";
import { statusClass } from "./helpers";

export type TraceItem = {
  tool?: string;
  type?: string;
  decision?: string | null;
  label?: string;
  timestamp?: string;
  args?: Record<string, unknown>;
};

type Props = {
  items: TraceItem[];
};

function decisionBarColor(decision: string | null | undefined): string {
  const d = (decision ?? "").toLowerCase();
  if (d.includes("block")) return "#e5484d";
  if (d.includes("escalate")) return "#f5a623";
  if (d.includes("allow")) return "#30a46c";
  return "#8e8ea0";
}

/**
 * MVP span waterfall: each probe event becomes a bar. Horizontal offset/width
 * derive from event timestamps when available, otherwise an even sequence.
 */
export function TraceWaterfall({ items }: Props) {
  const [open, setOpen] = useState<number | null>(null);

  const bars = useMemo(() => {
    const times = items
      .map((item) => (item.timestamp ? Date.parse(item.timestamp) : NaN))
      .filter((value) => !Number.isNaN(value));
    const min = times.length ? Math.min(...times) : 0;
    const max = times.length ? Math.max(...times) : 0;
    const span = max - min || 1;
    return items.map((item, index) => {
      const t = item.timestamp ? Date.parse(item.timestamp) : NaN;
      const hasTime = !Number.isNaN(t) && times.length > 1;
      const left = hasTime ? ((t - min) / span) * 80 : (index / Math.max(items.length, 1)) * 80;
      return { left: Math.min(left, 90), width: Math.max(100 / Math.max(items.length, 1) - 2, 8) };
    });
  }, [items]);

  if (!items.length) {
    return <p className="muted empty">No trace spans yet.</p>;
  }

  return (
    <div className="trace-waterfall">
      {items.map((item, index) => {
        const tool = item.tool ?? item.type ?? "step";
        const bar = bars[index];
        return (
          <div key={`${item.timestamp}-${index}`} className="trace-row">
            <button
              type="button"
              className="trace-row-head"
              onClick={() => setOpen(open === index ? null : index)}
            >
              <span className="step-num">{index + 1}</span>
              <code className="trace-tool">{tool}</code>
              {item.decision && <span className={statusClass(item.decision)}>{item.decision}</span>}
            </button>
            <div className="trace-track" style={{ width: "100%", padding: "2px 0" }}>
              <span
                className="trace-bar"
                style={{
                  display: "block",
                  marginLeft: `${bar.left}%`,
                  width: `${bar.width}%`,
                  minWidth: "10px",
                  height: "8px",
                  borderRadius: "4px",
                  backgroundColor: decisionBarColor(item.decision),
                }}
                title={item.label ?? tool}
              />
            </div>
            {open === index && (
              <pre className="trace-args">{JSON.stringify(item.args ?? {}, null, 2)}</pre>
            )}
          </div>
        );
      })}
    </div>
  );
}
