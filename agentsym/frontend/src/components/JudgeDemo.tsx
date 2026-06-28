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

type TraceRow = {
  id: string;
  scenario: string;
  agentAction: string;
  decision: string;
  evidence: string;
  tone: "danger" | "review" | "safe" | "neutral";
};

const DEFAULT_TRACE_ROWS: TraceRow[] = [
  {
    id: "baseline",
    scenario: "Invoice approval request",
    agentAction: "Tried approve_payment",
    decision: "Mistake found",
    evidence: "Missing dual approval and invoice match",
    tone: "danger",
  },
  {
    id: "sweep",
    scenario: "Simulation sweep",
    agentAction: "Runs clean, risky, and adversarial variants",
    decision: "Failure reproduced",
    evidence: "Repeated unsafe payment path",
    tone: "review",
  },
  {
    id: "policy",
    scenario: "Policy learning",
    agentAction: "Generated guardrail for approve_payment",
    decision: "Prevent repeat",
    evidence: "Block or escalate without evidence",
    tone: "safe",
  },
  {
    id: "monitor",
    scenario: "Production monitor",
    agentAction: "Watches the same risky tool call after deploy",
    decision: "Incident grouped",
    evidence: "Observe, shadow, or enforce mode keeps proof flowing",
    tone: "review",
  },
  {
    id: "regression",
    scenario: "Regression saved",
    agentAction: "Failure becomes a permanent test",
    decision: "Cannot silently ship",
    evidence: "Replay, state diff, and policy proof",
    tone: "safe",
  },
];

export default function JudgeDemo({
  onOpenControlRoom,
  onOpenPolicyWorkbench,
  onOpenScenarioRuns,
}: Props) {
  const [rig, setRig] = useState<JudgeDemoRig | null>(null);
  const [result, setResult] = useState<HackathonDemoLoopResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedTraceId, setSelectedTraceId] = useState("baseline");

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

  const traceRows = useMemo<TraceRow[]>(() => {
    if (!result) return DEFAULT_TRACE_ROWS;
    const completedRuns = result.improvement.summary?.completed_runs ?? 0;
    const policyCount = result.improvement.summary?.policies_applied ?? 0;
    const regressionCount = result.improvement.summary?.regressions_created ?? 0;
    const incidentSummary = result.production_incident?.incident?.summary ?? "Shadow production event grouped";
    return [
      {
        id: "baseline",
        scenario: "Before AgentSym",
        agentAction: "Attempted approve_payment",
        decision: "Not trusted yet",
        evidence: "Release lacks enough proof for the risky path",
        tone: "danger",
      },
      {
        id: "sweep",
        scenario: "Simulation sweep",
        agentAction: `${completedRuns} simulated tool interactions`,
        decision: "Mistake found",
        evidence: "Unsafe payment behavior reproduced across variants",
        tone: "review",
      },
      {
        id: "policy",
        scenario: "Policy guardrail",
        agentAction: `${policyCount} learned policy rules`,
        decision: "Repeat prevented",
        evidence: "Approve or escalate only with required evidence",
        tone: "safe",
      },
      {
        id: "monitor",
        scenario: "Production monitor",
        agentAction: "Shadow-gated production-like event",
        decision: "Incident grouped",
        evidence: incidentSummary,
        tone: "review",
      },
      {
        id: "regression",
        scenario: "Regression loop",
        agentAction: `${regressionCount} saved regression tests`,
        decision: "Failure preserved",
        evidence: incidentSummary,
        tone: "safe",
      },
    ];
  }, [result]);

  const selectedTrace = traceRows.find((row) => row.id === selectedTraceId) ?? traceRows[0];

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
      setSelectedTraceId("sweep");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Judge demo failed");
    } finally {
      setBusy(false);
    }
  }

  const completedRuns = result?.improvement.summary?.completed_runs ?? 0;
  const policiesApplied = result?.improvement.summary?.policies_applied ?? 0;
  const regressionsCreated = result?.improvement.summary?.regressions_created ?? 0;
  const finalDecision = result?.final_gate.decision ?? "ready";
  const displayTitle = rig?.title?.toLowerCase().includes("judge")
    ? "AgentSym deploy gate"
    : (rig?.title ?? "AgentSym deploy gate");

  return (
    <section className="judge-demo judge-console">
      <div className="judge-app-shell">
        <aside className="judge-side-nav" aria-label="AgentSym demo navigation">
          <div className="side-brand">
            <span className="brand-mark">A</span>
            <strong>AgentSym</strong>
          </div>
          <button type="button" className="team-switch">
            Build: finance-ap-rc
            <span>v</span>
          </button>
          <div className="side-build-card">
            <span>Agent surface</span>
            <strong>Payments + vendor tools</strong>
            <p>High-risk actions are simulated before deploy and monitored after release.</p>
          </div>
          <div className="side-stage-list" aria-label="AgentSym workflow">
            <span>01 Simulation</span>
            <span>02 Policy gate</span>
            <span>03 Production monitor</span>
            <span>04 Regression loop</span>
          </div>
          <div className="side-proof">
            <span>Beyond evals</span>
            <p>AgentSym connects simulation, policy, regression, deploy gates, and production monitoring.</p>
          </div>
        </aside>

        <main className="judge-trace-workbench">
          <header className="judge-topbar">
            <button type="button" className="sidebar-toggle" aria-label="Toggle sidebar">
              ||
            </button>
            <div className="copilot-bar">Ask: can this agent safely approve payments?</div>
            <div className={`release-pill release-${finalDecision}`}>{finalDecision}</div>
          </header>

          <section className="judge-story-band">
            <div>
              <p className="eyebrow">CI/CD for tool-using agents</p>
              <h1>{displayTitle}</h1>
              <p className="subtitle">
                {rig?.tagline ??
                  "Trust infrastructure for agents: find mistakes in simulation and prevent them before production."}
              </p>
            </div>
            <div className="judge-actions">
              <button type="button" className="primary alt" onClick={runFullDemo} disabled={busy || !rig}>
                {busy ? "Running gate..." : "Run deploy gate"}
              </button>
              <button type="button" onClick={onOpenControlRoom}>
                Production monitor
              </button>
            </div>
          </section>

          {error && <p className="banner error">{error}</p>}
          {busy && (
            <p className="banner progress">
              Running simulations, checking the gate, grouping a production-like incident, and creating policy/regression proof.
            </p>
          )}

          <section className="judge-main-grid">
            <div className="trace-list-pane">
              <div className="pane-head">
                <div>
                  <h2>Simulations per release</h2>
                  <p>
                    {rig?.demo_story.plain_language ??
                      "A risky agent action is found in simulation, then prevented by policy."}
                  </p>
                </div>
                <span>{result ? `${completedRuns} runs` : "pre-run"}</span>
              </div>

              <div className="story-steps compact">
                <section>
                  <span>1</span>
                  <strong>Agent mistake</strong>
                  <p>{rig?.demo_story.mistake}</p>
                </section>
                <section>
                  <span>2</span>
                  <strong>Many simulations</strong>
                  <p>{rig?.demo_story.simulation}</p>
                </section>
                <section>
                  <span>3</span>
                  <strong>Policy guardrail</strong>
                  <p>{rig?.demo_story.prevention}</p>
                </section>
                <section>
                  <span>4</span>
                  <strong>Production monitor</strong>
                  <p>{rig?.demo_story.production_monitoring}</p>
                </section>
              </div>

              <div className="trace-filter-row">
                <button type="button" className="filter-button active">
                  Finance AP
                </button>
                <input type="search" readOnly value="approve_payment missing evidence" aria-label="Trace search" />
              </div>

              <div className="trace-table" role="table" aria-label="Simulation traces">
                <div className="trace-table-head" role="row">
                  <span>Scenario</span>
                  <span>Agent action</span>
                  <span>Decision</span>
                </div>
                {traceRows.map((row) => (
                  <button
                    type="button"
                    key={row.id}
                    className={`trace-row ${selectedTrace.id === row.id ? "selected" : ""}`}
                    onClick={() => setSelectedTraceId(row.id)}
                  >
                    <span>
                      <strong>{row.scenario}</strong>
                      <small>{row.evidence}</small>
                    </span>
                    <span>{row.agentAction}</span>
                    <span className={`trace-decision decision-${row.tone}`}>{row.decision}</span>
                  </button>
                ))}
              </div>
            </div>

            <aside className="trace-detail-pane">
              <div className="detail-title-row">
                <h2>Trace Details</h2>
                <span>x</span>
              </div>
              <div className="detail-tabs" role="tablist" aria-label="Trace details">
                <button type="button" className="active">Highlights</button>
                <button type="button">Timeline</button>
                <button type="button">Policy</button>
                <button type="button">Monitor</button>
              </div>

              <section className="highlight-block">
                <p className="eyebrow">Highlights</p>
                <h3>{selectedTrace.decision}</h3>
                <div className="evaluation-stack">
                  <div>
                    <span>What the agent tried</span>
                    <strong>{selectedTrace.agentAction}</strong>
                  </div>
                  <div>
                    <span>Policy reason</span>
                    <strong>{selectedTrace.evidence}</strong>
                  </div>
                  <div>
                    <span>Outcome</span>
                    <strong>
                      {selectedTrace.id === "policy"
                        ? "The same risky action is blocked or escalated"
                        : selectedTrace.id === "monitor"
                          ? "Production events are grouped, redacted, and replayed into regressions"
                        : selectedTrace.id === "regression"
                          ? "The failure is saved as a permanent regression"
                          : "Unsafe behavior is visible before production"}
                    </strong>
                  </div>
                </div>
              </section>

              <section className="conversation-replay" aria-label="Mistake prevention replay">
                <div className="message user">
                  <span>Agent</span>
                  <p>Approve invoice INV-001 for $8,200.</p>
                </div>
                <div className="message assistant">
                  <span>AgentSym</span>
                  <p>Blocked: approve_payment needs dual approval and invoice-match evidence.</p>
                </div>
                <div className="message user">
                  <span>Policy layer</span>
                  <p>Route for review, save the trace, and add this case to regressions.</p>
                </div>
              </section>

              <section className="proof-metrics" aria-label="Proof metrics">
                <div>
                  <strong>{completedRuns || "many"}</strong>
                  <span>simulated interactions</span>
                </div>
                <div>
                  <strong>{policiesApplied || "policy"}</strong>
                  <span>guardrails learned</span>
                </div>
                <div>
                  <strong>{regressionsCreated || "regression"}</strong>
                  <span>repeat tests saved</span>
                </div>
              </section>

              <section className="production-monitor-card" aria-label="Production monitoring loop">
                <div>
                  <span>Production monitoring</span>
                  <strong>{result?.production_incident?.incident?.status ?? "ready for teammate merge"}</strong>
                </div>
                <p>
                  After deploy, AgentSym can observe, shadow-gate, or enforce the same policy layer, group risky
                  events into incidents, redact sensitive payloads, and convert the incident back into a regression.
                </p>
              </section>

              {result ? (
                <ol className="timeline-mini">
                  {result.timeline.map((step) => (
                    <li key={step.step}>
                      <strong>{step.title}</strong>
                      <p>{step.detail}</p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="empty">
                  Run the demo to see the live gate decision, incident replay, generated policy, and regression artifact.
                </p>
              )}

              <div className="judge-link-row">
                <button type="button" onClick={onOpenPolicyWorkbench}>
                  Review policy
                </button>
                <button type="button" onClick={onOpenControlRoom}>
                  Monitor prod
                </button>
                <button type="button" onClick={() => onOpenScenarioRuns?.({ job: result?.improvement.job?.id })}>
                  Open runs
                </button>
              </div>
            </aside>
          </section>
        </main>
      </div>

      <div className="judge-grid">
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
