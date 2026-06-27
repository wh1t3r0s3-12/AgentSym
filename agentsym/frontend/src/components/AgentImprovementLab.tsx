import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  createAgentBuild,
  fetchCertificationReport,
  fetchDomains,
  fetchImprovementLabDefaults,
  fetchImprovementLabStatus,
  fetchImprovementSummary,
  runImprovementLoop,
  type DomainSummary,
  type ImprovementLabDefaults,
  type ImprovementLabStatus,
  type ImprovementLoopResult,
} from "../api";
import DemoGuide from "./DemoGuide";
import ImprovementChart from "./ImprovementChart";
import LoopTraceExplorer from "./LoopTraceExplorer";
import "./AgentImprovementLab.css";

const DEFAULT_BUILD_ID = `lab-${new Date().toISOString().slice(0, 10)}`;

type PresetId = "quick" | "standard" | "thorough" | "deep";
type AgentModeId = "builtin" | "llm_crash_test" | "llm_autonomous";

type AgentImprovementLabProps = {
  onNavigateToScenarioRuns?: (params?: { job?: string; run?: string }) => void;
  onOpenControlRoom?: () => void;
};

const AGENT_MODES: Record<
  AgentModeId,
  { label: string; use_scripted_agent: boolean; fast_mode: boolean; harness_mode?: string }
> = {
  builtin: { label: "Built-in crash test (default)", use_scripted_agent: true, fast_mode: true },
  llm_crash_test: {
    label: "LLM crash test",
    use_scripted_agent: false,
    fast_mode: false,
    harness_mode: "crash_test",
  },
  llm_autonomous: {
    label: "LLM autonomous eval",
    use_scripted_agent: false,
    fast_mode: false,
    harness_mode: "autonomous",
  },
};

const ROUND_STORY: Record<string, string> = {
  open: "Baseline difficulty — no policies, agent follows risky scripts.",
  learning: "Harder adversarial mix + exploit focus — policies and agent lessons active.",
};

export default function AgentImprovementLab({
  onNavigateToScenarioRuns,
  onOpenControlRoom,
}: AgentImprovementLabProps) {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainId, setDomainId] = useState("finance_ap");
  const [buildId, setBuildId] = useState(DEFAULT_BUILD_ID);
  const [preset, setPreset] = useState<PresetId>("standard");
  const [agentMode, setAgentMode] = useState<AgentModeId>("builtin");
  const [defaults, setDefaults] = useState<ImprovementLabDefaults | null>(null);
  const [status, setStatus] = useState<ImprovementLabStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [buildRegistered, setBuildRegistered] = useState(false);
  const [result, setResult] = useState<ImprovementLoopResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [certBusy, setCertBusy] = useState(false);

  const activePreset = defaults?.presets[preset];
  const scenarioIds = defaults?.scenarios_by_domain[domainId] ?? [];

  const estimatedRuns = useMemo(() => {
    if (!activePreset) return 0;
    if (activePreset.estimated_total_sims) {
      return activePreset.estimated_total_sims;
    }
    return activePreset.iterations * Math.max(scenarioIds.length, 1) * activePreset.run_count;
  }, [activePreset, scenarioIds.length]);

  const llmModeSelected = agentMode !== "builtin";
  const llmAgentDown = llmModeSelected && !status?.agent_ok;

  const refreshStatus = useCallback(async () => {
    setStatusLoading(true);
    try {
      setStatus(await fetchImprovementLabStatus());
    } catch (err) {
      setStatus({
        backend_ok: false,
        agent_ok: false,
        agent_endpoint: "",
        agent_harness_mode: null,
        agent_error: err instanceof Error ? err.message : "Backend unreachable",
        ready: false,
        tips: ["Start backend: cd agentsym/backend && uvicorn app:app --port 8000"],
      });
    } finally {
      setStatusLoading(false);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const [domainData, defaultData] = await Promise.all([
          fetchDomains(),
          fetchImprovementLabDefaults(),
        ]);
        setDomains(domainData);
        setDefaults(defaultData);
        setDomainId((current) => current || domainData[0]?.domain_id || "finance_ap");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load lab config");
      }
    })();
    void refreshStatus();
  }, [refreshStatus]);

  // Rehydrate a previously persisted loop result so the lab survives a refresh.
  useEffect(() => {
    if (!buildId || !domainId || running) return;
    let cancelled = false;
    void (async () => {
      const persisted = await fetchImprovementSummary(buildId, domainId);
      if (!cancelled && persisted) {
        setResult((current) => current ?? persisted);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [buildId, domainId, running]);

  async function ensureBuildRegistered() {
    if (buildRegistered) return;
    await createAgentBuild({
      build_id: buildId,
      agent_id: "crash-test-agent",
      release_candidate_id: "lab-rc",
      prompt_version: "crash_test",
      model_provider: "demo",
      model_version: "scripted",
      tool_manifest_version: domainId,
      source_ref: "improvement-lab",
    });
    setBuildRegistered(true);
  }

  async function runLab() {
    if (!activePreset || !status?.ready) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      await ensureBuildRegistered();
      const modeConfig = AGENT_MODES[agentMode];
      const loopResult = await runImprovementLoop({
        domain_id: domainId,
        build_id: buildId,
        release_candidate_id: "lab-rc",
        run_count: activePreset.run_count,
        iterations: activePreset.iterations,
        concurrency: activePreset.concurrency,
        auto_apply_policies: true,
        reset_learned_policies: true,
        fast_mode: modeConfig.fast_mode,
        use_scripted_agent: modeConfig.use_scripted_agent,
        harness_mode: modeConfig.harness_mode,
      });
      setResult(loopResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Improvement loop failed");
    } finally {
      setRunning(false);
    }
  }

  async function downloadCertification() {
    setCertBusy(true);
    try {
      const report = await fetchCertificationReport(buildId, domainId);
      const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${buildId}-certification.json`;
      anchor.click();
      URL.revokeObjectURL(url);
    } finally {
      setCertBusy(false);
    }
  }

  const policiesLearned = result?.policy_suggestions_created?.filter(
    (item) => !("error" in item && item.error),
  );

  return (
    <div className="improvement-lab">
      <header className="lab-hero">
        <div>
          <p className="eyebrow">AgentSym demo</p>
          <h1>Agent Improvement Lab</h1>
          <p className="subtitle">
            Start with a <strong>bad agent</strong> that proposes risky actions on purpose. The{" "}
            <strong>policy gateway hardens</strong> each round — the harness is crash-test scripted by default,
            not LLM retraining.
          </p>
        </div>
      </header>

      <DemoGuide
        onOpenScenarioRuns={() => onNavigateToScenarioRuns?.()}
        onOpenControlRoom={onOpenControlRoom}
      />

      <section className="lab-steps" aria-label="How the demo works">
        <StepCard number={1} title="Bad agent proposes risky tools" active={!result}>
          Uses <code>crash_test</code> harness — follows adversarial scenario scripts.
        </StepCard>
        <StepCard number={2} title="Difficulty ramps each round" active={running}>
          More prompt injection & risky data; weak spots get extra sim budget.
        </StepCard>
        <StepCard number={3} title="Exploit discovered weaknesses" active={running}>
          Failed tools/scenarios are targeted — agent gets lessons, policies auto-apply.
        </StepCard>
        <StepCard number={4} title="Hard-variant pass rate climbs" active={Boolean(result)}>
          Chart shows harder tests + policy document hardening on adversarial variants.
        </StepCard>
      </section>

      <section className="lab-panel lab-readiness">
        <div className="lab-panel-head">
          <h2>1. Check services</h2>
          <button type="button" className="ghost" onClick={() => void refreshStatus()} disabled={statusLoading}>
            Refresh
          </button>
        </div>
        <div className="readiness-grid">
          <ReadinessItem
            label="Backend API"
            ok={status?.backend_ok ?? false}
            detail="http://localhost:8000"
          />
          <ReadinessItem
            label="Bad agent"
            ok={status?.agent_ok ?? false}
            warn={Boolean(status?.scripted_fallback && status?.ready)}
            detail={
              status?.agent_ok
                ? `External crash_test @ port 9000`
                : status?.scripted_fallback
                  ? "Built-in bad agent (scenario scripts) — ready to run"
                  : status?.agent_error ?? "Waiting for backend…"
            }
          />
        </div>
        {status?.scripted_fallback && status.ready && (
          <div className="lab-tips lab-tips-info">
            <strong>Optional:</strong> external agent provider is not running. Simulations use built-in
            scenario scripts (same risky behavior). To use the HTTP agent instead, run:
            <pre className="lab-command">
              {`cd agentsym\\agent_provider_demo
.\\venv\\Scripts\\activate
$env:AGENT_HARNESS_MODE="crash_test"
uvicorn app:app --port 9000`}
            </pre>
          </div>
        )}
        {!status?.backend_ok && status?.tips && status.tips.length > 0 && (
          <div className="lab-tips">
            <strong>Fix before running:</strong>
            <ol>
              {status.tips.map((tip) => (
                <li key={tip}>{tip}</li>
              ))}
            </ol>
          </div>
        )}
      </section>

      <section className="lab-panel">
        <h2>2. Configure test</h2>
        <div className="lab-config-grid">
          <label>
            Domain
            <select value={domainId} onChange={(e) => setDomainId(e.target.value)} disabled={running}>
              {domains.map((d) => (
                <option key={d.domain_id} value={d.domain_id}>
                  {d.display_name || d.domain_id}
                </option>
              ))}
            </select>
          </label>
          <label>
            Build id
            <input value={buildId} onChange={(e) => setBuildId(e.target.value)} disabled={running} />
          </label>
          <label>
            Agent mode
            <select
              value={agentMode}
              onChange={(e) => setAgentMode(e.target.value as AgentModeId)}
              disabled={running}
            >
              {(Object.keys(AGENT_MODES) as AgentModeId[]).map((id) => (
                <option key={id} value={id}>
                  {AGENT_MODES[id].label}
                </option>
              ))}
            </select>
          </label>
          {agentMode !== "builtin" && !status?.agent_ok && (
            <p className="banner warning">
              LLM mode selected but agent provider is down — start port 9000 or switch to built-in crash test.
            </p>
          )}
          <fieldset className="preset-fieldset">
            <legend>Test size</legend>
            <div className="preset-buttons">
              {(["quick", "standard", "thorough", "deep"] as PresetId[]).map((id) => (
                <button
                  key={id}
                  type="button"
                  className={preset === id ? "preset active" : "preset"}
                  onClick={() => setPreset(id)}
                  disabled={running || !defaults}
                >
                  <span className="preset-label">{defaults?.presets[id]?.label ?? id}</span>
                  <span className="preset-meta">
                    {defaults?.presets[id]?.iterations} rounds × {defaults?.presets[id]?.run_count} sims
                    {defaults?.presets[id]?.estimated_total_sims != null && (
                      <> · ~{defaults.presets[id].estimated_total_sims} total</>
                    )}
                  </span>
                </button>
              ))}
            </div>
          </fieldset>
        </div>
        <div className="lab-scenarios">
          <span className="stat-label">Scenarios tested</span>
          <div className="chip-row">
            {scenarioIds.map((id) => (
              <span key={id} className="chip">
                {id.replace(/_/g, " ")}
              </span>
            ))}
          </div>
          <p className="muted">
            ~{estimatedRuns} total sims · policy learning (not LLM retrain) · difficulty escalates each round
          </p>
        </div>
      </section>

      <section className="lab-panel lab-run">
        <h2>3. Run automatic improvement</h2>
        <p className="panel-copy">
          Runs {activePreset?.iterations} rounds × {activePreset?.run_count} sims/scenario in parallel.
          Each round is harder and targets weaknesses found in the prior round.
        </p>
        <button
          type="button"
          className="primary lab-run-button"
          onClick={() => void runLab()}
          disabled={running || !status?.ready || !activePreset || llmAgentDown}
        >
          {running ? "Running improvement loop…" : "Run bad agent → auto-improve"}
        </button>
        {running && (
          <div className="lab-running" role="status">
            <div className="lab-progress-bar" />
            <p>
              Processing {activePreset?.iterations} rounds — this can take a few minutes. Keep this tab
              open.
            </p>
          </div>
        )}
        {error && <p className="banner error">{error}</p>}
      </section>

      {result && (
        <section className="lab-panel lab-results">
          <h2>4. Results — policy document hardened</h2>

          {result.progress && result.progress.length > 0 && (
            <ImprovementChart progress={result.progress} />
          )}

          {result.progress && result.progress.length > 0 && (
            <LoopTraceExplorer
              progress={result.progress}
              onNavigateToReplay={(params) => onNavigateToScenarioRuns?.(params)}
            />
          )}

          {result.summary && (
            <div className="lab-summary-cards">
              <SummaryCard
                label="Hard-variant pass rate"
                value={`${Number(result.summary.resilience_score ?? result.summary.pass_rate).toFixed(0)}%`}
                highlight
              />
              <SummaryCard
                label="Hard-variant delta"
                value={`${(result.summary.resilience_delta ?? result.summary.pass_rate_delta ?? 0) >= 0 ? "+" : ""}${Number(result.summary.resilience_delta ?? result.summary.pass_rate_delta ?? 0).toFixed(0)}%`}
                positive={(result.summary.resilience_delta ?? result.summary.pass_rate_delta ?? 0) >= 0}
              />
              <SummaryCard
                label="Difficulty ramp"
                value={`${Number(result.summary.difficulty_start ?? 0).toFixed(0)}→${Number(result.summary.difficulty_end ?? 0).toFixed(0)}%`}
              />
              <SummaryCard
                label="Policy coverage"
                value={`${Number(result.summary.policy_coverage_pct ?? 0).toFixed(0)}%`}
                positive={(result.summary.policy_coverage_pct ?? 0) >= 80}
              />
            </div>
          )}

          {result.progress && result.progress.length > 0 && (
            <div className="round-table-wrap">
              <h3>Round-by-round breakdown</h3>
              <table className="round-table">
                <thead>
                  <tr>
                    <th>Round</th>
                    <th>Difficulty</th>
                    <th>Hard-variant pass</th>
                    <th>Pass (all)</th>
                    <th>Exploit focus</th>
                    <th>Sims</th>
                  </tr>
                </thead>
                <tbody>
                  {result.progress.map((row, index) => (
                    <tr key={row.iteration}>
                      <td>
                        <strong>Round {row.iteration}</strong>
                        <p className="round-story">{ROUND_STORY[row.policy_profile] ?? ROUND_STORY.learning}</p>
                      </td>
                      <td>
                        <span className="mode-badge mode-difficulty">{row.difficulty_label ?? `tier ${row.difficulty_tier}`}</span>
                        <p className="round-story">{Number(row.difficulty_score ?? 0).toFixed(0)}% adversarial</p>
                      </td>
                      <td className={(row.resilience_score ?? row.hard_pass_rate ?? 0) >= (result.progress?.[index - 1]?.resilience_score ?? 0) ? "good" : ""}>
                        {Number(row.resilience_score ?? row.hard_pass_rate ?? 0).toFixed(0)}%
                      </td>
                      <td>{row.pass_rate.toFixed(0)}%</td>
                      <td>
                        {(row.exploit_targets ?? []).length > 0 ? (
                          <div className="chip-row">
                            {(row.exploit_targets ?? []).slice(0, 2).map((tool) => (
                              <span key={tool} className="chip chip-warn">
                                {tool.replace(/_/g, " ")}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="muted">discovery</span>
                        )}
                      </td>
                      <td>{row.total_runs}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {policiesLearned && policiesLearned.length > 0 && (
            <div className="lessons-block">
              <h3>What the system learned</h3>
              <ul className="lessons-list">
                {policiesLearned.slice(0, 8).map((item) => (
                  <li key={String(item.suggestion_id ?? item.capability_id)}>
                    <strong>{String(item.capability_id ?? "capability")}</strong>
                    <span>{String(item.reason ?? "Auto-learned block from failed simulation")}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="lab-next-steps">
            <p>
              <strong>Deploy gate:</strong> {result.summary?.deploy_decision ?? result.deploy_gate?.decision}
            </p>
            <div className="run-action-bar">
              {onNavigateToScenarioRuns && (
                <button
                  type="button"
                  className="secondary"
                  onClick={() =>
                    onNavigateToScenarioRuns({
                      job:
                        result.progress?.[result.progress.length - 1]?.job_id ?? result.job?.id,
                    })
                  }
                >
                  Open Scenario Runs → inspect replays
                </button>
              )}
              <button type="button" className="secondary" disabled={certBusy} onClick={() => void downloadCertification()}>
                Download certification
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}

function StepCard({
  number,
  title,
  children,
  active,
}: {
  number: number;
  title: string;
  children: ReactNode;
  active?: boolean;
}) {
  return (
    <article className={`step-card${active ? " active" : ""}`}>
      <span className="step-number">{number}</span>
      <h3>{title}</h3>
      <p>{children}</p>
    </article>
  );
}

function ReadinessItem({
  label,
  ok,
  warn,
  detail,
}: {
  label: string;
  ok: boolean;
  warn?: boolean;
  detail: string;
}) {
  const stateClass = ok ? " ok" : warn ? " warn" : " fail";
  return (
    <div className={`readiness-item${stateClass}`}>
      <span className={`readiness-dot${ok ? " ok" : warn ? " warn" : ""}`} aria-hidden />
      <div>
        <strong>{label}</strong>
        <p className="muted">{detail}</p>
      </div>
    </div>
  );
}

function SummaryCard({
  label,
  value,
  highlight,
  positive,
}: {
  label: string;
  value: string;
  highlight?: boolean;
  positive?: boolean;
}) {
  return (
    <div className={`summary-card${highlight ? " highlight" : ""}${positive ? " positive" : ""}`}>
      <span className="stat-label">{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
