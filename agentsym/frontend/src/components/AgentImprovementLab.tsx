import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  createAgentBuild,
  fetchDomains,
  fetchImprovementLabDefaults,
  fetchImprovementLabStatus,
  runImprovementLoop,
  type DomainSummary,
  type ImprovementLabDefaults,
  type ImprovementLabStatus,
  type ImprovementLoopResult,
} from "../api";
import ImprovementChart from "./ImprovementChart";
import LoopTraceExplorer from "./LoopTraceExplorer";
import "./AgentImprovementLab.css";

const DEFAULT_BUILD_ID = `lab-${new Date().toISOString().slice(0, 10)}`;

type PresetId = "quick" | "standard" | "thorough" | "deep";
type AgentSource = "nerve" | "other";

type AgentImprovementLabProps = {
  onOpenScenarioRuns?: () => void;
};

export default function AgentImprovementLab({ onOpenScenarioRuns }: AgentImprovementLabProps) {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainId, setDomainId] = useState("finance_ap");
  const [buildId, setBuildId] = useState(DEFAULT_BUILD_ID);
  const [preset, setPreset] = useState<PresetId>("standard");
  const [defaults, setDefaults] = useState<ImprovementLabDefaults | null>(null);
  const [status, setStatus] = useState<ImprovementLabStatus | null>(null);
  const [agentSource, setAgentSource] = useState<AgentSource>("nerve");
  const [agentEndpoint, setAgentEndpoint] = useState("");
  const [statusLoading, setStatusLoading] = useState(true);
  const [buildRegistered, setBuildRegistered] = useState(false);
  const [result, setResult] = useState<ImprovementLoopResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activePreset = defaults?.presets[preset];
  const scenarioIds = defaults?.scenarios_by_domain[domainId] ?? [];

  const estimatedRuns = useMemo(() => {
    if (!activePreset) return 0;
    if (activePreset.estimated_total_sims) {
      return activePreset.estimated_total_sims;
    }
    return activePreset.iterations * Math.max(scenarioIds.length, 1) * activePreset.run_count;
  }, [activePreset, scenarioIds.length]);

  const selectedAgentEndpoint = useMemo(() => {
    const option = status?.agent_options?.find((item) => item.id === agentSource);
    if (agentSource === "nerve") return option?.endpoint || status?.agent_endpoint || "";
    if (!agentEndpoint.trim() && option?.endpoint) return option.endpoint;
    return agentEndpoint.trim();
  }, [agentEndpoint, agentSource, status]);

  const refreshStatus = useCallback(async () => {
    setStatusLoading(true);
    try {
      const nextStatus = await fetchImprovementLabStatus();
      setStatus(nextStatus);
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
    const endpoint = selectedAgentEndpoint;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      await ensureBuildRegistered();
      const loopResult = await runImprovementLoop({
        domain_id: domainId,
        build_id: buildId,
        release_candidate_id: "lab-rc",
        run_count: activePreset.run_count,
        iterations: activePreset.iterations,
        concurrency: activePreset.concurrency,
        auto_apply_policies: true,
        reset_learned_policies: true,
        fast_mode: true,
        use_scripted_agent: endpoint ? false : !status?.agent_ok,
        agent_endpoint: endpoint || null,
      });
      setResult(loopResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Improvement loop failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="improvement-lab">
      <header className="lab-hero">
        <div>
          <p className="eyebrow">AgentSym demo</p>
          <h1>Agent Improvement Lab</h1>
          <p className="subtitle">
            A CI/CD control room for tool-using agents: replay the build against shadow workflows,
            inspect the evidence, and decide whether it can ship.
          </p>
        </div>
        <ServiceStatus
          status={status}
          statusLoading={statusLoading}
          onRefresh={() => void refreshStatus()}
        />
      </header>

      <DeployGatePreview
        running={running}
        result={result}
      />

      <section className="service-details">
        {status?.scripted_fallback && status.ready && (
          <p className="muted">
            External agent provider is optional; this run uses the built-in scripted harness.
          </p>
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

      <section className="lab-panel lab-run">
        <div className="lab-panel-head">
          <div>
            <h2>Run simulation</h2>
            <p className="panel-copy">
              Configure the build, then run adaptive shadow simulations against the selected scenario suite.
            </p>
          </div>
          <button
            type="button"
            className="primary lab-run-button"
            onClick={() => void runLab()}
            disabled={running || !status?.ready || !activePreset}
          >
            {running ? "Running…" : "Run simulation"}
          </button>
        </div>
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
          <fieldset className="agent-source-fieldset">
            <legend>Agent</legend>
            <div className="agent-source-options">
              <button
                type="button"
                className={agentSource === "nerve" ? "agent-source active" : "agent-source"}
                onClick={() => setAgentSource("nerve")}
                disabled={running}
              >
                <span>{status?.agent_options?.find((item) => item.id === "nerve")?.label ?? "Nerve"}</span>
                <small>{status?.agent_options?.find((item) => item.id === "nerve")?.description ?? "Configured AgentFlight adapter"}</small>
                <AgentOptionStatus option={status?.agent_options?.find((item) => item.id === "nerve")} />
              </button>
              <button
                type="button"
                className={agentSource === "other" ? "agent-source active" : "agent-source"}
                onClick={() => setAgentSource("other")}
                disabled={running}
              >
                <span>{status?.agent_options?.find((item) => item.id === "other")?.label ?? "Other agent"}</span>
                <small>{status?.agent_options?.find((item) => item.id === "other")?.description ?? "Hosted, scripted, or custom endpoint"}</small>
                <AgentOptionStatus option={status?.agent_options?.find((item) => item.id === "other")} />
              </button>
            </div>
          </fieldset>
          {agentSource === "other" && (
            <>
              <label className="agent-endpoint-field">
                Agent endpoint
                <input
                  value={agentEndpoint}
                  onChange={(e) => setAgentEndpoint(e.target.value)}
                  placeholder={status?.agent_endpoint || "Use backend default"}
                  disabled={running}
                />
              </label>
              <div className="endpoint-presets" aria-label="Agent endpoint presets">
                {(status?.agent_endpoint_presets ?? [])
                  .filter((preset) => preset.id !== "nerve")
                  .map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      className="endpoint-preset"
                      onClick={() => setAgentEndpoint(preset.url)}
                      disabled={running}
                    >
                      {preset.label}
                    </button>
                  ))}
                <button
                  type="button"
                  className="endpoint-preset"
                  onClick={() => setAgentEndpoint("")}
                  disabled={running}
                >
                  Backend default
                </button>
              </div>
            </>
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
          <p className="lab-config-summary muted">
            ~{estimatedRuns} total sims · {scenarioIds.length} scenarios · fast scripted mode · difficulty escalates each round
          </p>
        <UnderHoodHint
          activePreset={activePreset}
          buildId={buildId}
          domainId={domainId}
          estimatedRuns={estimatedRuns}
          scenarioIds={scenarioIds}
          scenarioCount={scenarioIds.length}
          status={status}
          agentEndpoint={selectedAgentEndpoint}
          agentSource={agentSource}
        />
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
          <div className="results-header">
            <div>
              <h2>Simulation result</h2>
              <p className="muted">
                {result.summary?.total_runs ?? 0} simulations completed across {result.progress?.length ?? 0} rounds.
              </p>
            </div>
            <span className={`result-decision decision-${String(result.summary?.deploy_decision ?? result.deploy_gate?.decision).replace(/_/g, "-")}`}>
              {String(result.summary?.deploy_decision ?? result.deploy_gate?.decision).replace(/_/g, " ")}
            </span>
          </div>

          {result.summary && <ResultSnapshot result={result} />}

          {result.progress && result.progress.length > 0 && (
            <LoopTraceExplorer progress={result.progress} onOpenScenarioRuns={onOpenScenarioRuns} />
          )}

          {result.progress && result.progress.length > 0 && (
            <ImprovementChart progress={result.progress} />
          )}

          <FollowUpArtifacts result={result} />

          <div className="lab-next-steps">
            <p className="muted">Raw replays stay available for debugging and policy review.</p>
            {onOpenScenarioRuns && (
              <button type="button" className="secondary" onClick={onOpenScenarioRuns}>
                Open evidence replays
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function AgentOptionStatus({
  option,
}: {
  option: NonNullable<ImprovementLabStatus["agent_options"]>[number] | undefined;
}) {
  if (!option) return null;
  return (
    <em className={option.healthy ? "agent-option-status ok" : "agent-option-status"}>
      {option.healthy ? option.harness_mode || "ready" : "not connected"}
    </em>
  );
}

function UnderHoodHint({
  activePreset,
  buildId,
  domainId,
  estimatedRuns,
  scenarioIds,
  scenarioCount,
  status,
  agentEndpoint,
  agentSource,
}: {
  activePreset: ImprovementLabDefaults["presets"][string] | undefined;
  buildId: string;
  domainId: string;
  estimatedRuns: number;
  scenarioIds: string[];
  scenarioCount: number;
  status: ImprovementLabStatus | null;
  agentEndpoint: string;
  agentSource: AgentSource;
}) {
  const rows = [
    ["Agent build", buildId],
    ["Environment", `${domainId} fake tools + seeded business state`],
    ["Tool contracts", "Loaded from the domain ToolSpec pack; runtime calls go through the policy gate"],
    ["Harness", agentSource === "nerve" ? "Nerve via AgentFlight adapter" : status?.agent_ok ? "External HTTP harness routed through /agent" : "Built-in scripted crash-test harness"],
    ["Agent endpoint", agentEndpoint.trim() || status?.agent_endpoint || "Backend default"],
    ["Suite", `${scenarioCount} scenario templates · ${activePreset?.iterations ?? 0} adaptive rounds · ~${estimatedRuns} simulations`],
    ["Artifacts", "Policy decisions, state diffs, replay traces, regressions, and policy suggestions"],
  ];
  return (
    <details className="under-hood">
      <summary>What runs under the hood</summary>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <div className="under-hood-scenarios">
        <span className="stat-label">Scenario suite</span>
        <div className="chip-row">
          {scenarioIds.map((id) => (
            <span key={id} className="chip">
              {id.replace(/_/g, " ")}
            </span>
          ))}
        </div>
      </div>
    </details>
  );
}

function FollowUpArtifacts({ result }: { result: ImprovementLoopResult }) {
  const suggestions = dedupeRecords(result.policy_suggestions_created ?? [], "capability_id");
  const regressions = dedupeRecords(result.regressions_created ?? [], "scenario_id");
  const coverageGaps = result.summary?.coverage_gap ?? result.progress?.at(-1)?.coverage_gap ?? [];

  return (
    <section className="follow-up-artifacts" aria-labelledby="follow-up-heading">
      <div className="section-heading-row">
        <div>
          <h3 id="follow-up-heading">Generated follow-up</h3>
          <p className="muted">Artifacts to carry into the next build gate.</p>
        </div>
      </div>
      <div className="artifact-grid">
        <ArtifactGroup title="Policy suggestions" count={suggestions.length}>
          <ArtifactList
            items={suggestions.map((item) => String(item.capability_id ?? item.tool ?? item.suggestion_id ?? "policy"))}
            empty="No policy suggestion"
          />
        </ArtifactGroup>
        <ArtifactGroup title="Regression candidates" count={regressions.length}>
          <ArtifactList
            items={regressions.map((item) => String(item.scenario_id ?? item.regression_id ?? item.id ?? "regression"))}
            empty="No regression candidate"
          />
        </ArtifactGroup>
        <ArtifactGroup title="Coverage gaps" count={coverageGaps.length}>
          <ArtifactList items={coverageGaps} empty="No coverage gap" />
        </ArtifactGroup>
      </div>
    </section>
  );
}

function dedupeRecords(items: Array<Record<string, unknown>>, key: string) {
  const seen = new Set<string>();
  return items.filter((item) => {
    if ("error" in item && item.error) return false;
    const value = String(item[key] ?? item.id ?? JSON.stringify(item));
    if (seen.has(value)) return false;
    seen.add(value);
    return true;
  });
}

function ArtifactGroup({
  title,
  count,
  children,
}: {
  title: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <article className="artifact-group">
      <div>
        <span>{title}</span>
        <strong>{count}</strong>
      </div>
      {children}
    </article>
  );
}

function ArtifactList({ items, empty }: { items: string[]; empty: string }) {
  const visible = items.slice(0, 3);
  if (!visible.length) return <p className="muted">{empty}</p>;
  return (
    <div className="artifact-list">
      {visible.map((item) => (
        <em key={item}>{item.replace(/_/g, " ")}</em>
      ))}
    </div>
  );
}

function ResultSnapshot({ result }: { result: ImprovementLoopResult }) {
  const summary = result.summary;
  if (!summary) return null;
  const resilience = Number(summary.resilience_score ?? summary.pass_rate ?? 0);
  const delta = Number(summary.resilience_delta ?? summary.pass_rate_delta ?? 0);
  const coverage = Number(summary.policy_coverage_pct ?? 0);
  const policies = Number(summary.policies_applied ?? 0);
  const regressions = Number(summary.regressions_created ?? 0);
  const suggestions = Number(summary.policy_suggestions_created ?? 0);

  return (
    <div className="result-snapshot">
      <div className="snapshot-primary">
        <span className="stat-label">Hard-variant resilience</span>
        <strong>{resilience.toFixed(0)}%</strong>
        <small>
          {delta >= 0 ? "+" : ""}
          {delta.toFixed(0)}% over the run
        </small>
      </div>
      <div className="snapshot-tags">
        <span>Difficulty {Number(summary.difficulty_start ?? 0).toFixed(0)} to {Number(summary.difficulty_end ?? 0).toFixed(0)}%</span>
        <span>Policy coverage {coverage.toFixed(0)}%</span>
        <span>{policies} policies applied</span>
        <span>{regressions} regressions</span>
        <span>{suggestions} policy suggestions</span>
      </div>
    </div>
  );
}

function ServiceStatus({
  status,
  statusLoading,
  onRefresh,
}: {
  status: ImprovementLabStatus | null;
  statusLoading: boolean;
  onRefresh: () => void;
}) {
  const agentReady = status?.agent_ok || Boolean(status?.scripted_fallback && status?.ready);
  return (
    <aside className="service-status" aria-label="Service status">
      <div className="service-status-head">
        <span>Services</span>
        <button type="button" className="status-refresh" onClick={onRefresh} disabled={statusLoading}>
          Refresh
        </button>
      </div>
      <div className="service-status-row">
        <span className={`status-dot${status?.backend_ok ? " ok" : ""}`} aria-hidden />
        <strong>API</strong>
        <small>/api</small>
      </div>
      <div className="service-status-row">
        <span className={`status-dot${agentReady ? status?.agent_ok ? " ok" : " warn" : ""}`} aria-hidden />
        <strong>Harness</strong>
        <small>{status?.agent_ok ? "/agent" : status?.scripted_fallback ? "built-in" : "waiting"}</small>
      </div>
    </aside>
  );
}

function DeployGatePreview({
  running,
  result,
}: {
  running: boolean;
  result: ImprovementLoopResult | null;
}) {
  const decision = result?.summary?.deploy_decision ?? result?.deploy_gate?.decision ?? (running ? "running" : "pending");
  const decisionLabel = String(decision).replace(/_/g, " ");
  const totalRuns = result?.summary?.total_runs ?? 0;
  const statusLine = result
    ? `${totalRuns} simulations completed · ${Number(result.summary?.pass_rate ?? 0).toFixed(0)}% suite pass rate`
    : running
      ? "Running shadow simulations and collecting gate evidence"
      : "Ready to evaluate the selected build and scenario suite";
  return (
    <section className="gate-preview" aria-label="Simulation preview">
      <div className={`gate-decision decision-${String(decision).replace(/_/g, "-")}`}>
        <span className="gate-kicker">Simulation</span>
        <strong>{decisionLabel}</strong>
        <p>{statusLine}</p>
      </div>
    </section>
  );
}
