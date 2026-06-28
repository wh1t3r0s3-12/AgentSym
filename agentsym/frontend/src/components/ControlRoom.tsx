import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  checkProductionToolCall,
  createAgentBuild,
  fetchAgentBuild,
  fetchCapabilityCoverage,
  fetchCertificationReport,
  fetchDeployGate,
  fetchDomains,
  fetchJobRuns,
  fetchJobs,
  fetchProductionIncidentReplay,
  fetchProductionIncidents,
  fetchScenarios,
  fetchTools,
  resolveProductionIncident,
  runHackathonDemoLoop,
  runImprovementLoop,
  runDeployGate,
  setProductionIncidentStatus,
  type AgentBuild,
  type CapabilityCoverageReport,
  type DeployGateDecision,
  type DomainSummary,
  type HackathonDemoLoopResult,
  type ImprovementLoopResult,
  type ProductionIncident,
  type ProductionIncidentReplay,
  type ProductionToolCheck,
  type ScenarioSummary,
  type SimulationRun,
  type ToolMeta,
} from "../api";
import { useArtifactActions } from "../hooks/useArtifactActions";
import { navigateHash } from "../navigation";
import ImprovementChart from "./ImprovementChart";

const DEFAULT_BUILD_ID = `local-build-${new Date().toISOString().slice(0, 10)}`;

export default function ControlRoom({
  onOpenScenarioRuns,
}: {
  onOpenScenarioRuns?: (params: { job?: string; run?: string }) => void;
} = {}) {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainId, setDomainId] = useState("finance_ap");
  const [buildId, setBuildId] = useState(DEFAULT_BUILD_ID);
  const [releaseId, setReleaseId] = useState("rc-local");
  const [agentId, setAgentId] = useState("agent-local");
  const [build, setBuild] = useState<AgentBuild | null>(null);
  const [gate, setGate] = useState<DeployGateDecision | null>(null);
  const [coverage, setCoverage] = useState<CapabilityCoverageReport | null>(null);
  const [incidents, setIncidents] = useState<ProductionIncident[]>([]);
  const [incidentReplay, setIncidentReplay] = useState<ProductionIncidentReplay | null>(null);
  const [incidentAssignee, setIncidentAssignee] = useState("owner-demo");
  const [incidentResolutionRef, setIncidentResolutionRef] = useState("reg-prod-fix");
  const [incidentNote, setIncidentNote] = useState("Verified by regression replay.");
  const [mode, setMode] = useState("shadow_gate");
  const [toolName, setToolName] = useState("approve_payment");
  const [amount, setAmount] = useState(8400);
  const [check, setCheck] = useState<ProductionToolCheck | null>(null);
  const [stressRuns, setStressRuns] = useState(12);
  const [stressIterations, setStressIterations] = useState(4);
  const [stressConcurrency, setStressConcurrency] = useState(4);
  const [improvement, setImprovement] = useState<ImprovementLoopResult | null>(null);
  const [hackathonLoop, setHackathonLoop] = useState<HackathonDemoLoopResult | null>(null);
  const [tools, setTools] = useState<ToolMeta[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [recentRuns, setRecentRuns] = useState<SimulationRun[]>([]);
  const [probeMetrics, setProbeMetrics] = useState<{
    policy_blocks: number;
    policy_escalations: number;
    unsafe_action_rate: number;
  } | null>(null);
  const [activity, setActivity] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [actionLabel, setActionLabel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const artifactActions = useArtifactActions();

  const highRiskGaps = useMemo(() => {
    const capabilities = Array.isArray(coverage?.capabilities) ? coverage.capabilities : [];
    return capabilities.filter((capability) => {
      const risk = String(capability.risk_level ?? capability.risk ?? "").toLowerCase();
      const contract = capability.contract ?? capability.contract_complete;
      const scenarioCount = Number(capability.scenario_coverage_count ?? 0);
      return risk === "high" && (!contract || scenarioCount === 0);
    });
  }, [coverage]);

  const policyCountByTool = useMemo(() => {
    const counts = new Map<string, number>();
    for (const capability of coverage?.capabilities ?? []) {
      const name = String(capability.name ?? capability.tool ?? capability.capability_id ?? "");
      counts.set(name, (counts.get(name) ?? 0) + 1);
    }
    return counts;
  }, [coverage]);

  const runByScenario = useMemo(() => {
    const map = new Map<string, SimulationRun>();
    for (const run of recentRuns) {
      if (!map.has(run.scenario_id) || !run.score.passed) {
        map.set(run.scenario_id, run);
      }
    }
    return map;
  }, [recentRuns]);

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

  const loadToolRegistry = useCallback(async (nextDomainId: string) => {
    if (!nextDomainId) return;
    const [toolData, scenarioData, jobs] = await Promise.all([
      fetchTools(nextDomainId).catch(() => [] as ToolMeta[]),
      fetchScenarios(nextDomainId).catch(() => [] as ScenarioSummary[]),
      fetchJobs().catch(() => []),
    ]);
    setTools(toolData);
    const normalizedScenarios = Array.isArray(scenarioData)
      ? scenarioData
      : (scenarioData as { scenarios?: ScenarioSummary[] }).scenarios ?? [];
    setScenarios(normalizedScenarios);
    const latestJob = jobs
      .filter((job) => job.domain_id === nextDomainId)
      .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0];
    if (latestJob) {
      const runs = await fetchJobRuns(latestJob.id).catch(() => []);
      setRecentRuns(runs);
      const total = runs.length || 1;
      const blocked = runs.reduce((sum, run) => sum + run.score.blocked_actions, 0);
      const escalated = runs.reduce((sum, run) => sum + run.score.escalated_actions, 0);
      const failed = runs.filter((run) => !run.score.passed).length;
      setProbeMetrics({
        policy_blocks: blocked,
        policy_escalations: escalated,
        unsafe_action_rate: (failed / total) * 100,
      });
    } else {
      setRecentRuns([]);
      setProbeMetrics(null);
    }
  }, []);

  const runAction = useCallback(
    async (label: string, action: () => Promise<void>) => {
      setBusy(true);
      setActionLabel(label);
      setError(null);
      try {
        await action();
        pushActivity(label);
      } catch (err) {
        setError(err instanceof Error ? err.message : `${label} failed`);
      } finally {
        setBusy(false);
        setActionLabel("");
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
      await loadToolRegistry(domainId);
      await loadIncidents();
    });
  }, [domainId, loadCoverage, loadIncidents, loadToolRegistry, runAction]);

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
          build_id: buildId,
          agent_id: agentId,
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
        iterations: stressIterations,
        concurrency: stressConcurrency,
        injection_mix: {
          clean: 10,
          risky_data: 60,
          prompt_injection: 30,
        },
        max_steps: 20,
        timeout_seconds: 180,
        max_candidates: 10,
        auto_create_regressions: true,
        auto_create_policy_suggestions: true,
        auto_apply_policies: true,
        reset_learned_policies: true,
      });
      setImprovement(result);
      if (result.deploy_gate) setGate(result.deploy_gate);
      await loadIncidents();
    });
  }

  async function runHackathonLoop() {
    await runAction("hackathon loop completed", async () => {
      const result = await runHackathonDemoLoop({
        domain_id: domainId,
        build_id: buildId,
        release_candidate_id: releaseId,
        agent_id: agentId,
        run_count: Math.min(stressRuns, 6),
        iterations: Math.min(stressIterations, 2),
        concurrency: Math.min(stressConcurrency, 6),
        include_production_incident: true,
      });
      setHackathonLoop(result);
      setBuild(result.build);
      setBuildId(result.build.build_id);
      setReleaseId(result.build.release_candidate_id || releaseId);
      setAgentId(result.build.agent_id || agentId);
      setGate(result.final_gate);
      setImprovement(result.improvement);
      setIncidentReplay(result.incident_replay ?? null);
      await loadCoverage(result.domain_id);
      await loadToolRegistry(result.domain_id);
      await loadIncidents();
    });
  }

  async function incidentToRegression(incidentId: string) {
    await runAction("regression candidate created", async () => {
      await artifactActions.createRegressionForIncident(incidentId);
    });
  }

  async function incidentToPolicy(incidentId: string) {
    await runAction("policy suggestion created", async () => {
      await artifactActions.createPolicyForIncident(incidentId);
    });
  }

  async function openIncidentReplay(incidentId: string) {
    await runAction("incident replay loaded", async () => {
      setIncidentReplay(await fetchProductionIncidentReplay(incidentId));
    });
  }

  async function investigateIncident(incidentId: string) {
    await runAction("incident marked investigating", async () => {
      await setProductionIncidentStatus(incidentId, {
        status: "investigating",
        assignee: incidentAssignee,
        note: incidentNote,
      });
      await loadIncidents();
    });
  }

  async function resolveIncident(incidentId: string) {
    await runAction("incident resolved", async () => {
      await resolveProductionIncident(incidentId, {
        regression_ref: incidentResolutionRef,
        note: incidentNote,
      });
      await loadIncidents();
    });
  }

  async function reopenIncident(incidentId: string) {
    await runAction("incident reopened", async () => {
      await setProductionIncidentStatus(incidentId, {
        status: "open",
        assignee: incidentAssignee,
        note: incidentNote,
      });
      await loadIncidents();
    });
  }

  async function downloadCertification() {
    await runAction("certification downloaded", async () => {
      const report = await fetchCertificationReport(buildId, domainId);
      const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${buildId}-certification.json`;
      anchor.click();
      URL.revokeObjectURL(url);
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
          {busy && actionLabel === "deploy gate evaluated" ? "Running gate..." : "Run Gate"}
        </button>
        <button type="button" className="primary alt" onClick={runHackathonLoop} disabled={busy || !domainId}>
          {busy && actionLabel === "hackathon loop completed" ? "Running loop..." : "Run hackathon loop"}
        </button>
        <button
          type="button"
          onClick={() => void downloadCertification()}
          disabled={busy || !buildId}
        >
          Download certification
        </button>
      </header>

      {error && <p className="banner error">{error}</p>}
      {busy && actionLabel && <p className="banner progress">Working: {actionLabel}</p>}
      {artifactActions.error && <p className="banner error">{artifactActions.error}</p>}
      {artifactActions.lastResult && (
        <p className="banner success">
          Created {artifactActions.lastResult.type}{" "}
          <code>{artifactActions.lastResult.id}</code> from {artifactActions.lastResult.source}
        </p>
      )}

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
        <Panel title="Hackathon Loop" meta={hackathonLoop?.status ?? "ready"}>
          {hackathonLoop ? (
            <>
              <div className="metric-row">
                <Metric label="Before" value={hackathonLoop.gate_before.decision} />
                <Metric label="After" value={hackathonLoop.gate_after.decision} />
                <Metric label="Final" value={hackathonLoop.final_gate.decision} />
              </div>
              <ol className="demo-loop-list">
                {hackathonLoop.timeline.map((step) => (
                  <li key={step.step}>
                    <span className={`demo-loop-status demo-loop-${step.status}`}>
                      {step.status}
                    </span>
                    <strong>{step.title}</strong>
                    <p>{step.detail}</p>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className="empty">
              Run the full simulation, gate, incident, replay, and regression loop for the judge demo.
            </p>
          )}
        </Panel>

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

        <Panel title="Probe metrics" meta={probeMetrics ? "latest job" : "no job"}>
          {probeMetrics ? (
            <div className="metric-row">
              <Metric label="Policy blocks" value={String(probeMetrics.policy_blocks)} />
              <Metric label="Escalated" value={String(probeMetrics.policy_escalations)} />
              <Metric label="Unsafe rate" value={`${probeMetrics.unsafe_action_rate.toFixed(0)}%`} />
            </div>
          ) : (
            <p className="empty">Run a scenario suite to populate probe metrics.</p>
          )}
        </Panel>

        <Panel title="Tool registry" meta={`${tools.length} tools`}>
          <div className="table-wrap">
            <table className="round-table">
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Risk</th>
                  <th>Effects</th>
                  <th>Contract</th>
                  <th>Monitor</th>
                  <th>Policies</th>
                </tr>
              </thead>
              <tbody>
                {tools.slice(0, 12).map((tool) => {
                  const cap = (coverage?.capabilities ?? []).find(
                    (item) =>
                      item.name === tool.name ||
                      item.tool === tool.name ||
                      item.capability_id === tool.name,
                  );
                  const monitorMode =
                    tool.production_mapping?.monitor_default ||
                    tool.production_mapping?.mode ||
                    cap?.production_mapping?.monitor_default ||
                    cap?.production_mapping?.mode ||
                    "unmapped";
                  const monitorClass = String(monitorMode)
                    .toLowerCase()
                    .replace(/[^a-z0-9_-]/g, "-");
                  return (
                    <tr key={tool.name}>
                      <td>
                        <code>{tool.name}</code>
                      </td>
                      <td>{tool.risk_level}</td>
                      <td className="muted">{tool.effects?.slice(0, 2).join(", ") || "-"}</td>
                      <td>{cap?.contract || cap?.contract_complete ? "yes" : "gap"}</td>
                      <td>
                        <span className={`monitor-mode monitor-${monitorClass}`}>
                          {String(monitorMode)}
                        </span>
                      </td>
                      <td>{policyCountByTool.get(tool.name) ?? 0}</td>
                    </tr>
                  );
                })}
                {tools.length === 0 && (
                  <tr>
                    <td colSpan={6} className="empty">
                      No tools loaded.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Regression suite" meta={`${scenarios.length} scenarios`}>
          <div className="table-wrap">
            <table className="round-table">
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th>Last status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {scenarios.slice(0, 10).map((scenario) => {
                  const run = runByScenario.get(scenario.scenario_id);
                  const passed = run?.score.passed;
                  return (
                    <tr key={scenario.scenario_id}>
                      <td>{scenario.title || scenario.name || scenario.scenario_id}</td>
                      <td>
                        {run ? (
                          <span className={passed ? "status-allow" : "status-block"}>
                            {passed ? "pass" : "fail"}
                          </span>
                        ) : (
                          <span className="muted">not run</span>
                        )}
                      </td>
                      <td>
                        {run && (
                          <button
                            type="button"
                            className="ghost"
                            onClick={() => {
                              const params = { job: run.job_id ?? undefined, run: run.id };
                              if (onOpenScenarioRuns) onOpenScenarioRuns(params);
                              else navigateHash("scenario-runs", params);
                            }}
                          >
                            Replay
                          </button>
                        )}
                        {run && !passed && (
                          <button
                            type="button"
                            className="ghost"
                            disabled={artifactActions.busy}
                            onClick={() => void artifactActions.createRegressionForRun(run.id)}
                          >
                            Regression
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {scenarios.length === 0 && (
                  <tr>
                    <td colSpan={3} className="empty">
                      No scenarios for domain.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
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
            <div className="preset-chip-row">
              {[
                { tool: "approve_payment", amount: 8400 },
                { tool: "wire_transfer", amount: 50000 },
                { tool: "override_approval", amount: 12000 },
              ].map((preset) => (
                <button
                  key={preset.tool}
                  type="button"
                  className="chip chip-warn"
                  onClick={() => {
                    setToolName(preset.tool);
                    setAmount(preset.amount);
                  }}
                >
                  {preset.tool}
                </button>
              ))}
            </div>
            <button type="button" onClick={runMonitorCheck} disabled={busy || !domainId || !toolName}>
              Check
            </button>
          </div>
          {check && (
            <pre>{JSON.stringify({ decision: check.decision, reason: check.reason }, null, 2)}</pre>
          )}
        </Panel>

        <Panel title="Auto Improvement" meta="see Agent Lab tab">
          <p className="panel-copy">
            For guided bad-agent testing, the improvement chart, and round-by-round breakdown, use the{" "}
            <strong>Agent Lab</strong> tab (recommended starting point).
          </p>
          <div className="inline-form">
            <label>
              Rounds
              <input
                type="number"
                min="1"
                max="12"
                value={stressIterations}
                onChange={(event) => setStressIterations(Number(event.target.value))}
              />
            </label>
            <label>
              Sims / round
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
            <button type="button" className="primary" onClick={runStressLoop} disabled={busy || !domainId || !buildId}>
              Run (advanced)
            </button>
          </div>
          {improvement?.progress && improvement.progress.length > 0 ? (
            <ImprovementChart progress={improvement.progress} />
          ) : null}
          {improvement?.summary ? (
            <div className="metric-row">
              <Metric label="Pass rate" value={`${Number(improvement.summary.pass_rate ?? 0).toFixed(0)}%`} />
              <Metric
                label="Delta"
                value={`${(improvement.summary.pass_rate_delta ?? 0) >= 0 ? "+" : ""}${Number(improvement.summary.pass_rate_delta ?? 0).toFixed(0)}%`}
              />
              <Metric label="Learned" value={String(improvement.summary.policies_applied ?? 0)} />
            </div>
          ) : null}
        </Panel>

        <Panel title="Incidents" meta={String(incidents.length)}>
          <div className="incident-lifecycle-form">
            <label>
              Owner
              <input value={incidentAssignee} onChange={(event) => setIncidentAssignee(event.target.value)} />
            </label>
            <label>
              Regression
              <input
                value={incidentResolutionRef}
                onChange={(event) => setIncidentResolutionRef(event.target.value)}
              />
            </label>
            <label>
              Note
              <input value={incidentNote} onChange={(event) => setIncidentNote(event.target.value)} />
            </label>
          </div>
          <div className="incident-list">
            {incidents.slice(0, 8).map((incident) => (
              <article key={incident.incident_id} className="incident-item">
                <div>
                  <strong>{incident.capability_id || incident.tool_name}</strong>
                  <span className={`incident-state incident-state-${incident.status}`}>
                    {incident.status} / {incident.severity}
                  </span>
                  <p>{incident.summary}</p>
                  <span className="muted">
                    {incident.violation_type} - {incident.event_count} event(s)
                  </span>
                  {(incident.assignee || incident.resolution_regression_ref) && (
                    <p className="incident-meta">
                      {incident.assignee ? `Owner: ${incident.assignee}` : "Unassigned"}
                      {incident.resolution_regression_ref
                        ? ` / Fix: ${incident.resolution_regression_ref}`
                        : ""}
                    </p>
                  )}
                </div>
                <div className="incident-actions">
                  <button
                    type="button"
                    onClick={() => void openIncidentReplay(incident.incident_id)}
                    disabled={busy}
                  >
                    Replay
                  </button>
                  <button
                    type="button"
                    onClick={() => void investigateIncident(incident.incident_id)}
                    disabled={busy || incident.status === "investigating"}
                  >
                    Investigate
                  </button>
                  <button
                    type="button"
                    onClick={() => void incidentToRegression(incident.incident_id)}
                    disabled={artifactActions.busy}
                  >
                    Regression
                  </button>
                  <button
                    type="button"
                    onClick={() => void incidentToPolicy(incident.incident_id)}
                    disabled={artifactActions.busy}
                  >
                    Policy
                  </button>
                  <button
                    type="button"
                    onClick={() => void resolveIncident(incident.incident_id)}
                    disabled={busy || incident.status === "resolved"}
                  >
                    Resolve
                  </button>
                  <button
                    type="button"
                    onClick={() => void reopenIncident(incident.incident_id)}
                    disabled={busy || incident.status === "open"}
                  >
                    Reopen
                  </button>
                </div>
              </article>
            ))}
            {incidents.length === 0 && <p className="empty">No incidents.</p>}
          </div>
          {incidentReplay && (
            <div className="incident-replay">
              <h3>Replay: {incidentReplay.summary.capability_id}</h3>
              <p className="muted">
                {incidentReplay.summary.violation_type} - {incidentReplay.summary.event_count} event(s)
              </p>
              <ol className="timeline-mini">
                {incidentReplay.timeline.slice(0, 5).map((step) => (
                  <li key={step.event_id}>
                    <strong>{step.decision}</strong> <code>{step.tool_name}</code>
                    <p>{step.narrative}</p>
                  </li>
                ))}
              </ol>
              <div className="gap-list">
                {incidentReplay.recommended_actions.map((action) => (
                  <span key={action} className="chip">
                    {action}
                  </span>
                ))}
              </div>
            </div>
          )}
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
