import { useEffect, useMemo, useState } from "react";
import {
  fetchJudgeDemoRig,
  runHackathonDemoLoop,
  type HackathonDemoLoopResult,
  type JudgeDemoRig,
} from "../api";

type Props = {
  onOpenControlRoom?: () => void;
  onOpenPolicyWorkbench?: () => void;
  onOpenScenarioRuns?: (params?: { job?: string; run?: string }) => void;
};

export default function JudgeDemo({
  onOpenControlRoom,
  onOpenPolicyWorkbench,
  onOpenScenarioRuns,
}: Props) {
  const [rig, setRig] = useState<JudgeDemoRig | null>(null);
  const [result, setResult] = useState<HackathonDemoLoopResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        setRig(await fetchJudgeDemoRig());
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load judge demo rig");
      }
    })();
  }, []);

  const completedFeatureIds = useMemo(() => {
    if (!result) return new Set<string>();
    return new Set([
      "simulate",
      "gate",
      "monitor",
      "incident",
      "policy",
      "regression",
      "certify",
    ]);
  }, [result]);

  async function runFullDemo() {
    if (!rig) return;
    setBusy(true);
    setError(null);
    try {
      const payload = await runHackathonDemoLoop({
        domain_id: rig.default_domain_id,
        build_id: rig.default_build_id,
        release_candidate_id: "rc-judge",
        agent_id: "judge-demo-agent",
        iterations: 2,
        run_count: 4,
        concurrency: 4,
        include_production_incident: true,
      });
      setResult(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Judge demo failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="judge-demo">
      <header className="judge-hero">
        <div>
          <p className="eyebrow">AgentSym judge rig</p>
          <h1>{rig?.title ?? "AgentSym judge demo rig"}</h1>
          <p className="subtitle">
            {rig?.tagline ??
              "A guided release loop for simulation, deploy gates, production incidents, policies, and regressions."}
          </p>
        </div>
        <div className="judge-actions">
          <button type="button" className="primary alt" onClick={runFullDemo} disabled={busy || !rig}>
            {busy ? "Running full demo..." : "Run full judge demo"}
          </button>
          <button type="button" onClick={onOpenControlRoom}>
            Open Control Room
          </button>
        </div>
      </header>

      {error && <p className="banner error">{error}</p>}
      {busy && <p className="banner progress">Running simulation, gate, production incident, replay, policy, and regression loop.</p>}

      <div className="judge-grid">
        <article className="control-panel judge-panel-wide">
          <div className="panel-head">
            <h2>Live release loop</h2>
            <span className="count">{result?.final_gate.decision ?? "not run"}</span>
          </div>
          {result ? (
            <>
              <div className="metric-row">
                <Metric label="Before" value={result.gate_before.decision} />
                <Metric label="After" value={result.gate_after.decision} />
                <Metric label="Final" value={result.final_gate.decision} />
                <Metric label="Policies" value={String(result.improvement.summary?.policies_applied ?? 0)} />
              </div>
              <ol className="demo-loop-list">
                {result.timeline.map((step) => (
                  <li key={step.step}>
                    <span className={`demo-loop-status demo-loop-${step.status}`}>{step.status}</span>
                    <strong>{step.title}</strong>
                    <p>{step.detail}</p>
                  </li>
                ))}
              </ol>
              <div className="judge-link-row">
                <button type="button" onClick={onOpenControlRoom}>
                  Inspect incidents and gate
                </button>
                <button type="button" onClick={onOpenPolicyWorkbench}>
                  Review generated policies
                </button>
                <button
                  type="button"
                  onClick={() => onOpenScenarioRuns?.({ job: result.improvement.job?.id })}
                >
                  Open simulation runs
                </button>
              </div>
            </>
          ) : (
            <p className="empty">
              Click the demo button to generate a build, run simulations, evaluate the gate, ingest a production incident,
              and create regression/policy artifacts.
            </p>
          )}
        </article>

        <article className="control-panel judge-panel-wide">
          <div className="panel-head">
            <h2>Trust proof</h2>
            <span className="count">{rig?.trust_proofs.length ?? 0}</span>
          </div>
          <div className="trust-proof-grid">
            {(rig?.trust_proofs ?? []).map((proof) => (
              <section key={proof.id} className="trust-proof-card">
                <strong>{proof.label}</strong>
                <p>{proof.evidence}</p>
              </section>
            ))}
          </div>
        </article>

        <article className="control-panel">
          <div className="panel-head">
            <h2>Real-world engines</h2>
            <span className="count">{rig?.engines.length ?? 0}</span>
          </div>
          <div className="engine-grid">
            {(rig?.engines ?? []).map((engine) => (
              <section key={engine.engine_id} className="engine-card">
                <strong>{engine.name}</strong>
                <p>{engine.agent_persona}</p>
                <span className="muted">{engine.risk}</span>
                <div className="policy-chip-row">
                  {engine.demo_tools.slice(0, 3).map((tool) => (
                    <span key={tool} className="chip">
                      {tool}
                    </span>
                  ))}
                </div>
              </section>
            ))}
          </div>
        </article>

        <article className="control-panel">
          <div className="panel-head">
            <h2>Feature coverage</h2>
            <span className="count">{completedFeatureIds.size || 0}/{rig?.feature_checklist.length ?? 0}</span>
          </div>
          <ul className="judge-checklist">
            {(rig?.feature_checklist ?? []).map((feature) => (
              <li key={feature.id} className={completedFeatureIds.has(feature.id) ? "done" : ""}>
                <span>{completedFeatureIds.has(feature.id) ? "done" : "ready"}</span>
                <div>
                  <strong>{feature.label}</strong>
                  <p>{feature.surface}</p>
                </div>
              </li>
            ))}
          </ul>
        </article>

        <article className="control-panel judge-panel-wide">
          <div className="panel-head">
            <h2>Talk track</h2>
            <span className="count">90 sec</span>
          </div>
          <ol className="activity-list">
            {(rig?.script ?? []).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ol>
        </article>
      </div>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="metric">
      <span className="stat-label">{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
