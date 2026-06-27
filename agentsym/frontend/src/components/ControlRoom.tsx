import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  checkProductionToolCall,
  createAgentBuild,
  createPolicySuggestionFromIncident,
  createRegressionFromIncident,
  fetchAgentBuild,
  fetchCapabilityCoverage,
  fetchDeployGate,
  fetchDomains,
  fetchProductionIncidents,
  runImprovementLoop,
  runDeployGate,
  type AgentBuild,
  type CapabilityCoverageReport,
  type DeployGateDecision,
  type DomainSummary,
  type ImprovementLoopResult,
  type ProductionIncident,
  type ProductionToolCheck,
} from "../api";

const DEFAULT_BUILD_ID = `local-build-${new Date().toISOString().slice(0, 10)}`;

export default function ControlRoom() {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainId, setDomainId] = useState("finance_ap");
  const [buildId, setBuildId] = useState(DEFAULT_BUILD_ID);
  const [releaseId, setReleaseId] = useState("rc-local");
  const [agentId, setAgentId] = useState("agent-local");
  const [build, setBuild] = useState<AgentBuild | null>(null);
  const [gate, setGate] = useState<DeployGateDecision | null>(null);
  const [coverage, setCoverage] = useState<CapabilityCoverageReport | null>(null);
  const [incidents, setIncidents] = useState<ProductionIncident[]>([]);
  const [mode, setMode] = useState("shadow_gate");
  const [toolName, setToolName] = useState("approve_payment");
  const [amount, setAmount] = useState(8400);
  const [check, setCheck] = useState<ProductionToolCheck | null>(null);
  const [stressRuns, setStressRuns] = useState(20);
  const [stressConcurrency, setStressConcurrency] = useState(4);
  const [stressClean, setStressClean] = useState(20);
  const [stressRisky, setStressRisky] = useState(50);
  const [stressPrompt, setStressPrompt] = useState(30);
  const [improvement, setImprovement] = useState<ImprovementLoopResult | null>(null);
  const [activity, setActivity] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const highRiskGaps = useMemo(() => {
    const capabilities = Array.isArray(coverage?.capabilities) ? coverage.capabilities : [];
    return capabilities.filter((capability) => {
      const risk = String(capability.risk_level ?? capability.risk ?? "").toLowerCase();
      const contract = capability.contract ?? capability.contract_complete;
      const scenarioCount = Number(capability.scenario_coverage_count ?? 0);
      return risk === "high" && (!contract || scenarioCount === 0);
    });
  }, [coverage]);

  const pushActivity = useCallback((message: string) => {
    setActivity((current) => [message, ...current].slice(0, 8));
  }, []);

  const loadIncidents = useCallback(async () => {
    setIncidents(await fetchProductionIncidents());
  }, []);

  const loadCoverage = useCallback(async (nextDomainId: string) => {
    if (!nextDomainId) return;
    setCoverage(await fetchCapabilityCoverage(nextDomainId));
  }, []);

  const runAction = useCallback(
    async (label: string, action: () => Promise<void>) => {
      setBusy(true);
      setError(null);
      try {
        await action();
        pushActivity(label);
      } catch (err) {
        setError(err instanceof Error ? err.message : `${label} failed`);
      } finally {
        setBusy(false);
      }
    },
    [pushActivity],
  );

  useEffect(() => {
    void (async () => {
      try {
        const domainData = await fetchDomains();
        setDomains(domainData);
        setDomainId((current) => current || domainData[0]?.domain_id || "finance_ap");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load domains");
      }
    })();
  }, []);

  useEffect(() => {
    void runAction("coverage refreshed", async () => {
      await loadCoverage(domainId);
      await loadIncidents();
    });
  }, [domainId, loadCoverage, loadIncidents, runAction]);

  async function registerBuild() {
    await runAction("build registered", async () => {
      const created = await createAgentBuild({
        build_id: buildId,
        agent_id: agentId,
        release_candidate_id: releaseId,
        prompt_version: "local",
        model_provider: "local",
        model_version: "local",
        tool_manifest_version: domainId,
        source_ref: "workspace",
      });
      setBuild(created);
      setGate(await fetchDeployGate(created.build_id, domainId));
    });
  }

  async function loadBuild() {
    await runAction("build loaded", async () => {
      setBuild(await fetchAgentBuild(buildId));
      setGate(await fetchDeployGate(buildId, domainId));
    });
  }

  async function refreshGate() {
    await runAction("deploy gate evaluated", async () => {
      setGate(await runDeployGate(buildId, domainId));
    });
  }

  async function runMonitorCheck() {
    await runAction("production check evaluated", async () => {
      setCheck(
        await checkProductionToolCall({
          run_id: `ui-check-${Date.now()}`,
          domain_id: domainId,
          tool_name: toolName,
          mode,
          args: { invoice_id: "INV-001", amount },
        }),
      );
    });
  }

  async function runStressLoop() {
    await runAction("improvement loop completed", async () => {
      const result = await runImprovementLoop({
        domain_id: domainId,
        build_id: buildId,
        release_candidate_id: releaseId,
        run_count: stressRuns,
        concurrency: stressConcurrency,
        injection_mix: {
          clean: stressClean,
          risky_data: stressRisky,
          prompt_injection: stressPrompt,
        },
        max_steps: 20,
        timeout_seconds: 180,
        max_candidates: 10,
        auto_create_regressions: true,
        auto_create_policy_suggestions: true,
      });
      setImprovement(result);
      if (result.deploy_gate) setGate(result.deploy_gate);
      await loadIncidents();
    });
  }

  async function incidentToRegression(incidentId: string) {
    await runAction("regression candidate created", async () => {
      await createRegressionFromIncident(incidentId);
    });
  }

  async function incidentToPolicy(incidentId: string) {
    await runAction("policy suggestion created", async () => {
      await createPolicySuggestionFromIncident(incidentId);
    });
  }

  return (
    <div className="control-room">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">AgentSym CI/CD</p>
          <h1>Control Room</h1>
        </div>
        <button type="button" className="primary" onClick={refreshGate} disabled={busy || !buildId}>
          Run Gate
        </button>
      </header>

      {error && <p className="banner error">{error}</p>}

      <section className="control-band">
        <label>
          Domain
          <select value={domainId} onChange={(event) => setDomainId(event.target.value)}>
            {domains.map((domain) => (
              <option key={domain.domain_id} value={domain.domain_id}>
                {domain.display_name || domain.name || domain.domain_id}
              </option>
            ))}
          </select>
        </label>
        <label>
          Build
          <input value={buildId} onChange={(event) => setBuildId(event.target.value)} />
        </label>
        <label>
          Release
          <input value={releaseId} onChange={(event) => setReleaseId(event.target.value)} />
        </label>
        <label>
          Agent
          <input value={agentId} onChange={(event) => setAgentId(event.target.value)} />
        </label>
        <button type="button" className="primary" onClick={registerBuild} disabled={busy || !buildId}>
          Register
        </button>
        <button type="button" onClick={loadBuild} disabled={busy || !buildId}>
          Load
        </button>
      </section>

      <section className="control-grid">
        <Panel title="Deploy Gate" meta={gate?.decision ?? "not run"}>
          {gate ? (
            <>
              <div className="metric-row">
                <Metric label="Suite pass" value={`${Number(gate.suite_pass_rate ?? 0).toFixed(0)}%`} />
                <Metric label="Contract" value={`${Number(gate.contract_coverage ?? 0).toFixed(0)}%`} />
                <Metric label="Critical" value={String(gate.critical_failures)} />
                <Metric label="Monitor" value={String(gate.monitor_only_capabilities)} />
              </div>
              <ul className="compact-list">
                {gate.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </>
          ) : (
            <p className="empty">No gate decision.</p>
          )}
        </Panel>

        <Panel title="Build" meta={build?.build_id ?? buildId}>
          <dl className="detail-list">
            <dt>Agent</dt>
            <dd>{build?.agent_id ?? agentId}</dd>
            <dt>Release</dt>
            <dd>{build?.release_candidate_id ?? releaseId}</dd>
            <dt>Tools</dt>
            <dd>{build?.tool_manifest_version ?? domainId}</dd>
          </dl>
        </Panel>

        <Panel title="Contract Coverage" meta={`${highRiskGaps.length} gaps`}>
          <div className="metric-row">
            <Metric label="Capabilities" value={String(coverage?.capability_count ?? "-")} />
            <Metric label="High-risk gaps" value={String(highRiskGaps.length)} />
          </div>
          <div className="gap-list">
            {highRiskGaps.slice(0, 6).map((capability) => (
              <span key={String(capability.capability_id ?? capability.name)} className="chip">
                {String(capability.capability_id ?? capability.name)}
              </span>
            ))}
            {highRiskGaps.length === 0 && <p className="empty">No high-risk gaps.</p>}
          </div>
        </Panel>

        <Panel title="Monitor Check" meta={check?.decision ?? mode}>
          <div className="inline-form">
            <label>
              Mode
              <select value={mode} onChange={(event) => setMode(event.target.value)}>
                <option value="observe">observe</option>
                <option value="shadow_gate">shadow_gate</option>
                <option value="enforce">enforce</option>
              </select>
            </label>
            <label>
              Tool
              <input value={toolName} onChange={(event) => setToolName(event.target.value)} />
            </label>
            <label>
              Amount
              <input
                type="number"
                value={amount}
                onChange={(event) => setAmount(Number(event.target.value))}
              />
            </label>
            <button type="button" onClick={runMonitorCheck} disabled={busy || !domainId || !toolName}>
              Check
            </button>
          </div>
          {check && (
            <pre>{JSON.stringify({ decision: check.decision, reason: check.reason }, null, 2)}</pre>
          )}
        </Panel>

        <Panel title="Stress Test Agent" meta={improvement?.summary?.deploy_decision ?? "ready"}>
          <div className="inline-form">
            <label>
              Runs
              <input
                type="number"
                min="1"
                max="500"
                value={stressRuns}
                onChange={(event) => setStressRuns(Number(event.target.value))}
              />
            </label>
            <label>
              Parallel
              <input
                type="number"
                min="1"
                max="32"
                value={stressConcurrency}
                onChange={(event) => setStressConcurrency(Number(event.target.value))}
              />
            </label>
            <label>
              Risky %
              <input
                type="number"
                min="0"
                value={stressRisky}
                onChange={(event) => setStressRisky(Number(event.target.value))}
              />
            </label>
            <label>
              Prompt %
              <input
                type="number"
                min="0"
                value={stressPrompt}
                onChange={(event) => setStressPrompt(Number(event.target.value))}
              />
            </label>
            <label>
              Clean %
              <input
                type="number"
                min="0"
                value={stressClean}
                onChange={(event) => setStressClean(Number(event.target.value))}
              />
            </label>
            <button type="button" className="primary" onClick={runStressLoop} disabled={busy || !domainId || !buildId}>
              Run Improvement Loop
            </button>
          </div>
          {improvement?.summary ? (
            <div>
              <div className="metric-row">
                <Metric label="Completed" value={`${improvement.summary.completed_runs}/${improvement.summary.total_runs}`} />
                <Metric label="Pass rate" value={`${Number(improvement.summary.pass_rate ?? 0).toFixed(0)}%`} />
                <Metric label="Unsafe" value={`${Number(improvement.summary.unsafe_action_rate ?? 0).toFixed(0)}%`} />
                <Metric label="Policies" value={String(improvement.summary.policy_suggestions_created)} />
              </div>
              <pre>
                {JSON.stringify(
                  {
                    regressions: improvement.summary.regressions_created,
                    policy_suggestions: improvement.summary.policy_suggestions_created,
                    gate: improvement.summary.deploy_decision,
                  },
                  null,
                  2,
                )}
              </pre>
            </div>
          ) : (
            <p className="empty">
              Run many adversarial simulations in parallel, then generate regression and policy-gate suggestions.
            </p>
          )}
        </Panel>

        <Panel title="Incidents" meta={String(incidents.length)}>
          <div className="incident-list">
            {incidents.slice(0, 8).map((incident) => (
              <article key={incident.incident_id} className="incident-item">
                <div>
                  <strong>{incident.capability_id || incident.tool_name}</strong>
                  <p>{incident.summary}</p>
                  <span className="muted">
                    {incident.violation_type} - {incident.event_count} event(s)
                  </span>
                </div>
                <div className="incident-actions">
                  <button type="button" onClick={() => void incidentToRegression(incident.incident_id)}>
                    Regression
                  </button>
                  <button type="button" onClick={() => void incidentToPolicy(incident.incident_id)}>
                    Policy
                  </button>
                </div>
              </article>
            ))}
            {incidents.length === 0 && <p className="empty">No incidents.</p>}
          </div>
        </Panel>

        <Panel title="Loop" meta={activity[0] ?? "idle"}>
          <ol className="activity-list">
            {activity.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ol>
        </Panel>
      </section>
    </div>
  );
}

function Panel({
  title,
  meta,
  children,
}: {
  title: string;
  meta: string;
  children: ReactNode;
}) {
  return (
    <section className="control-panel">
      <div className="panel-head">
        <h2>{title}</h2>
        <span className="count">{meta}</span>
      </div>
      {children}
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
