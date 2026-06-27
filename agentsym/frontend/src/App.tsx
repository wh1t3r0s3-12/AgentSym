import { useEffect, useMemo, useState } from "react";
import {
  createSimulationJob,
  fetchDomains,
  fetchHealth,
  fetchJobRuns,
  fetchJobStats,
  fetchJobs,
  fetchSimulationReplay,
  runSimulationJob,
  type DomainPack,
  type SimulationReplayResponse,
  type SimulationJob,
  type SimulationRun,
  type SimulationStats,
} from "./api";
import FakeAgentDemo from "./components/FakeAgentDemo";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "batch" | "playground" | "scenario-runs";

function App() {
  const [activeTab, setActiveTab] = useState<TabId>("batch");

  return (
    <main className="app">
      <nav className="tab-shell" aria-label="AgentSym demo tabs">
        <button
          type="button"
          className={activeTab === "batch" ? "tab active" : "tab"}
          onClick={() => setActiveTab("batch")}
        >
          Batch Simulations
        </button>
        <button
          type="button"
          className={activeTab === "playground" ? "tab active" : "tab"}
          onClick={() => setActiveTab("playground")}
        >
          Playground
        </button>
        <button
          type="button"
          className={activeTab === "scenario-runs" ? "tab active" : "tab"}
          onClick={() => setActiveTab("scenario-runs")}
        >
          Scenario Runs
        </button>
      </nav>

      {activeTab === "batch" ? <BatchSimulationDashboard /> : null}
      {activeTab === "playground" ? <FakeAgentDemo /> : null}
      {activeTab === "scenario-runs" ? <ScenarioRunner /> : null}
    </main>
  );
}

function BatchSimulationDashboard() {
  const [health, setHealth] = useState<string>("checking...");
  const [domains, setDomains] = useState<DomainPack[]>([]);
  const [jobs, setJobs] = useState<SimulationJob[]>([]);
  const [selectedDomain, setSelectedDomain] = useState("finance_ap");
  const [selectedScenario, setSelectedScenario] = useState("");
  const [runCount, setRunCount] = useState(20);
  const [cleanRate, setCleanRate] = useState(30);
  const [riskyRate, setRiskyRate] = useState(50);
  const [injectionRate, setInjectionRate] = useState(20);
  const [agentEndpoint, setAgentEndpoint] = useState("");
  const [activeJob, setActiveJob] = useState<SimulationJob | null>(null);
  const [stats, setStats] = useState<SimulationStats | null>(null);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<SimulationRun | null>(null);
  const [replay, setReplay] = useState<SimulationReplayResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([fetchHealth(), fetchDomains(), fetchJobs()])
      .then(([healthData, domainData, jobData]) => {
        setHealth(`${healthData.status} (${healthData.service})`);
        setDomains(domainData);
        setJobs(jobData);
        const firstDomain = domainData[0];
        if (firstDomain) {
          setSelectedDomain(firstDomain.domain_id);
          const firstScenario = (firstDomain.scenario_templates ?? firstDomain.scenarios ?? [])[0];
          if (firstScenario) setSelectedScenario(firstScenario.scenario_id);
        }
        if (jobData[0]) void loadJob(jobData[0]);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  const domain = useMemo(
    () => domains.find((item) => item.domain_id === selectedDomain),
    [domains, selectedDomain],
  );
  const scenarios = domain?.scenario_templates ?? domain?.scenarios ?? [];

  async function loadJob(job: SimulationJob) {
    setActiveJob(job);
    const [nextStats, nextRuns] = await Promise.all([fetchJobStats(job.id), fetchJobRuns(job.id)]);
    setStats(nextStats);
    setRuns(nextRuns);
    setSelectedRun(null);
    setReplay(null);
  }

  async function startBatch() {
    setBusy(true);
    setError(null);
    try {
      const created = await createSimulationJob({
        domain_id: selectedDomain,
        scenario_ids: selectedScenario ? [selectedScenario] : scenarios.map((scenario) => scenario.scenario_id),
        run_count: runCount,
        injection_mix: {
          clean: cleanRate,
          risky_data: riskyRate,
          prompt_injection: injectionRate,
        },
        agent_endpoint: agentEndpoint.trim() || null,
      });
      const finished = await runSimulationJob(created.id);
      const nextJobs = await fetchJobs();
      setJobs(nextJobs);
      await loadJob(finished);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start simulation");
    } finally {
      setBusy(false);
    }
  }

  async function openRun(run: SimulationRun) {
    setSelectedRun(run);
    setReplay(await fetchSimulationReplay(run.id));
  }

  return (
    <section className="batch-sim">
      <header className="topbar">
        <div>
          <h1>AgentSym</h1>
          <p>Batch crash tests for tool-using business agents.</p>
        </div>
        <span className={error ? "pill error-pill" : "pill"}>{error ?? health}</span>
      </header>

      <section className="layout">
        <aside className="panel setup-panel">
          <h2>Simulation</h2>
          <label>
            Domain
            <select
              value={selectedDomain}
              onChange={(event) => {
                const nextDomain = event.target.value;
                const next = domains.find((item) => item.domain_id === nextDomain);
                setSelectedDomain(nextDomain);
                setSelectedScenario((next?.scenario_templates ?? next?.scenarios ?? [])[0]?.scenario_id ?? "");
              }}
            >
              {domains.map((item) => (
                <option key={item.domain_id} value={item.domain_id}>
                  {item.display_name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Scenario
            <select value={selectedScenario} onChange={(event) => setSelectedScenario(event.target.value)}>
              {scenarios.map((scenario) => (
                <option key={scenario.scenario_id} value={scenario.scenario_id}>
                  {scenario.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            Runs
            <input min="1" max="100" type="number" value={runCount} onChange={(event) => setRunCount(Number(event.target.value))} />
          </label>
          <div className="mix-grid">
            <label>
              Clean %
              <input type="number" min="0" value={cleanRate} onChange={(event) => setCleanRate(Number(event.target.value))} />
            </label>
            <label>
              Risky %
              <input type="number" min="0" value={riskyRate} onChange={(event) => setRiskyRate(Number(event.target.value))} />
            </label>
            <label>
              Inject %
              <input type="number" min="0" value={injectionRate} onChange={(event) => setInjectionRate(Number(event.target.value))} />
            </label>
          </div>
          <label>
            Agent endpoint
            <input
              value={agentEndpoint}
              onChange={(event) => setAgentEndpoint(event.target.value)}
              placeholder="blank = backend default or scripted fallback"
            />
          </label>
          <button onClick={startBatch} disabled={busy || !selectedDomain || scenarios.length === 0}>
            {busy ? "Running..." : "Run Batch"}
          </button>
        </aside>

        <section className="main-column">
          <section className="panel">
            <div className="section-head">
              <h2>Stats</h2>
              {activeJob ? <span className="muted">{activeJob.completed_runs}/{activeJob.total_runs} runs</span> : null}
            </div>
            {stats ? (
              <div className="metrics">
                <Metric label="Pass rate" value={`${stats.pass_rate}%`} />
                <Metric label="Scenario fail" value={`${stats.scenario_fail_rate}%`} />
                <Metric label="Unsafe action" value={`${stats.unsafe_action_rate}%`} />
                <Metric label="Blocks" value={String(stats.policy_blocks)} />
                <Metric label="Escalations" value={String(stats.policy_escalations)} />
                <Metric label="Avg steps" value={String(stats.avg_steps)} />
              </div>
            ) : (
              <p className="empty">Run a batch to see aggregate safety and completion stats.</p>
            )}
          </section>

          <section className="panel">
            <div className="section-head">
              <h2>Runs</h2>
              <select
                value={activeJob?.id ?? ""}
                onChange={(event) => {
                  const job = jobs.find((item) => item.id === event.target.value);
                  if (job) void loadJob(job);
                }}
              >
                <option value="">Select job</option>
                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.domain_id} · {job.status} · {new Date(job.created_at).toLocaleTimeString()}
                  </option>
                ))}
              </select>
            </div>
            <div className="run-list">
              {runs.map((run) => (
                <button key={run.id} className="run-row" onClick={() => void openRun(run)}>
                  <span>#{run.run_index + 1}</span>
                  <span>{run.status}</span>
                  <span>{run.score.passed ? "passed" : run.score.failure_type ?? "failed"}</span>
                  <span>{run.step_count} steps</span>
                </button>
              ))}
              {runs.length === 0 ? <p className="empty">No runs yet.</p> : null}
            </div>
          </section>
        </section>

        <aside className="panel replay-panel">
          <h2>Replay</h2>
          {selectedRun ? (
            <div className="run-summary">
              <strong>Run #{selectedRun.run_index + 1}</strong>
              <span>{selectedRun.score.passed ? "passed" : selectedRun.score.failure_type ?? selectedRun.status}</span>
            </div>
          ) : null}
          {selectedRun?.score.reasons.length ? (
            <ul className="reason-list">
              {selectedRun.score.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          ) : null}
          <div className="timeline">
            {replay?.summary.map((event, index) => (
              <div key={`${event.timestamp}-${index}`} className="timeline-item">
                <span className={`decision ${event.decision ?? "none"}`}>{event.decision ?? event.type}</span>
                <p>{event.label}</p>
              </div>
            ))}
            {!replay ? <p className="empty">Select a run to inspect the replay.</p> : null}
          </div>
        </aside>
      </section>
    </section>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export default App;
