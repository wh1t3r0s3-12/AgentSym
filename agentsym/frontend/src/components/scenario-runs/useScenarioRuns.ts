import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createSimulationJob,
  fetchDomains,
  fetchHealth,
  fetchJobRuns,
  fetchJobStats,
  fetchJobs,
  fetchScenarios,
  fetchScorecard,
  fetchSimulationReplay,
  runSimulationJob,
  type DomainSummary,
  type ScenarioSummary,
  type ScorecardResult,
  type SimulationJob,
  type SimulationReplayResponse,
  type SimulationRun,
  type SimulationStats,
} from "../../api";
import { normalizeDomains, normalizeScenarios, scenarioLookup, type RunPhase } from "./helpers";

const JOB_STORAGE_KEY = "agentsym:last_job_id";

type DeepLink = {
  jobId?: string;
  runId?: string;
};

export function useScenarioRuns(deepLink?: DeepLink) {
  const [health, setHealth] = useState("checking...");
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainsLoading, setDomainsLoading] = useState(false);
  const [domainsError, setDomainsError] = useState<string | null>(null);
  const [domainId, setDomainId] = useState("");

  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [scenariosLoading, setScenariosLoading] = useState(false);
  const [scenariosError, setScenariosError] = useState<string | null>(null);
  const [selectedScenarioIds, setSelectedScenarioIds] = useState<string[]>([]);

  const [runCount, setRunCount] = useState(1);
  const [runPhase, setRunPhase] = useState<RunPhase>("idle");
  const [runError, setRunError] = useState<string | null>(null);
  const [resultWarnings, setResultWarnings] = useState<string[]>([]);

  const [jobs, setJobs] = useState<SimulationJob[]>([]);
  const [jobsLoading, setJobsLoading] = useState(false);
  const [job, setJob] = useState<SimulationJob | null>(null);
  const [stats, setStats] = useState<SimulationStats | null>(null);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [replay, setReplay] = useState<SimulationReplayResponse | null>(null);
  const [scorecard, setScorecard] = useState<ScorecardResult | null>(null);
  const pollRef = useRef<number | null>(null);

  const scenarioById = useMemo(() => scenarioLookup(scenarios), [scenarios]);
  const selectedRun = runs.find((run) => run.id === selectedRunId) ?? runs[0] ?? null;
  const selectedScenario = selectedRun ? scenarioById.get(selectedRun.scenario_id) ?? null : null;
  const isBusy = runPhase !== "idle";

  const selectAllScenarios = useCallback(() => {
    setSelectedScenarioIds(scenarios.map((scenario) => scenario.scenario_id));
  }, [scenarios]);

  const toggleScenario = useCallback((scenarioId: string, checked: boolean) => {
    setSelectedScenarioIds((current) =>
      checked ? [...new Set([...current, scenarioId])] : current.filter((id) => id !== scenarioId),
    );
  }, []);

  const loadDomains = useCallback(async () => {
    setDomainsLoading(true);
    setDomainsError(null);
    try {
      const [healthData, domainData] = await Promise.all([fetchHealth(), fetchDomains()]);
      setHealth(`${healthData.status} (${healthData.service})`);
      const normalized = normalizeDomains(domainData);
      setDomains(normalized);
      setDomainId((current) => current || normalized[0]?.domain_id || "");
    } catch (err) {
      setDomains([]);
      setDomainId("");
      setDomainsError(err instanceof Error ? err.message : "Failed to load domains");
    } finally {
      setDomainsLoading(false);
    }
  }, []);

  const loadScenarios = useCallback(async (nextDomainId: string) => {
    if (!nextDomainId) {
      setScenarios([]);
      setSelectedScenarioIds([]);
      return;
    }

    setScenariosLoading(true);
    setScenariosError(null);
    try {
      const nextScenarios = normalizeScenarios(await fetchScenarios(nextDomainId));
      setScenarios(nextScenarios);
      setSelectedScenarioIds(nextScenarios.map((scenario) => scenario.scenario_id));
    } catch (err) {
      setScenarios([]);
      setSelectedScenarioIds([]);
      setScenariosError(err instanceof Error ? err.message : "Failed to load scenarios");
    } finally {
      setScenariosLoading(false);
    }
  }, []);

  const loadJobs = useCallback(async () => {
    setJobsLoading(true);
    try {
      setJobs(await fetchJobs());
    } catch {
      setJobs([]);
    } finally {
      setJobsLoading(false);
    }
  }, []);

  const loadJobResults = useCallback(
    async (jobId: string, preferredRunId?: string) => {
      sessionStorage.setItem(JOB_STORAGE_KEY, jobId);
      const [statsResult, runsResult, jobList] = await Promise.allSettled([
        fetchJobStats(jobId),
        fetchJobRuns(jobId),
        fetchJobs(),
      ]);
      if (jobList.status === "fulfilled") setJobs(jobList.value);
      if (statsResult.status === "fulfilled") setStats(statsResult.value);
      if (runsResult.status === "fulfilled") {
        setRuns(runsResult.value);
        const match =
          runsResult.value.find((run) => run.id === preferredRunId) ?? runsResult.value[0] ?? null;
        if (match) {
          setSelectedRunId(match.id);
          setReplay(await fetchSimulationReplay(match.id));
          setScorecard(await fetchScorecard(match.id));
        }
      }
      const fromList = jobList.status === "fulfilled" ? jobList.value.find((j) => j.id === jobId) : null;
      if (fromList) setJob(fromList);
    },
    [],
  );

  const openRun = useCallback(async (run: SimulationRun) => {
    setSelectedRunId(run.id);
    setReplay(await fetchSimulationReplay(run.id));
    setScorecard(await fetchScorecard(run.id));
  }, []);

  const selectJob = useCallback(
    async (jobId: string) => {
      setRunError(null);
      try {
        await loadJobResults(jobId);
      } catch (err) {
        setRunError(err instanceof Error ? err.message : "Failed to load job");
      }
    },
    [loadJobResults],
  );

  const runSuite = useCallback(async () => {
    if (!domainId) {
      setRunError("Choose a domain first.");
      return;
    }
    if (selectedScenarioIds.length === 0) {
      setRunError("Select at least one scenario.");
      return;
    }

    setRunPhase("creating");
    setRunError(null);
    setResultWarnings([]);
    setJob(null);
    setStats(null);
    setRuns([]);
    setSelectedRunId(null);
    setReplay(null);
    setScorecard(null);

    try {
      const created = await createSimulationJob({
        domain_id: domainId,
        scenario_ids: selectedScenarioIds,
        run_count: Math.max(1, Math.min(100, runCount)),
      });
      setJob(created);
      sessionStorage.setItem(JOB_STORAGE_KEY, created.id);

      setRunPhase("running");
      pollRef.current = window.setInterval(() => {
        void fetchJobRuns(created.id)
          .then(setRuns)
          .catch(() => undefined);
      }, 2000);

      const finished = await runSimulationJob(created.id);
      if (pollRef.current) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      setJob(finished);

      setRunPhase("loading-results");
      const warnings: string[] = [];
      try {
        setStats(await fetchJobStats(finished.id));
      } catch (reason) {
        warnings.push(`Stats unavailable: ${reason}`);
      }
      try {
        const runsResult = await fetchJobRuns(finished.id);
        setRuns(runsResult);
        if (runsResult[0]) await openRun(runsResult[0]);
      } catch (reason) {
        warnings.push(`Runs unavailable: ${reason}`);
      }
      setResultWarnings(warnings);
      await loadJobs();
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Scenario suite run failed");
    } finally {
      if (pollRef.current) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      setRunPhase("idle");
    }
  }, [domainId, loadJobs, openRun, runCount, selectedScenarioIds]);

  useEffect(() => {
    void loadDomains();
    void loadJobs();
  }, [loadDomains, loadJobs]);

  useEffect(() => {
    void loadScenarios(domainId);
    setJob(null);
    setStats(null);
    setRuns([]);
    setSelectedRunId(null);
    setReplay(null);
    setScorecard(null);
    setRunError(null);
    setResultWarnings([]);
  }, [domainId, loadScenarios]);

  useEffect(() => {
    const jobId = deepLink?.jobId ?? sessionStorage.getItem(JOB_STORAGE_KEY) ?? undefined;
    if (jobId) {
      void loadJobResults(jobId, deepLink?.runId);
    }
  }, [deepLink?.jobId, deepLink?.runId, loadJobResults]);

  useEffect(
    () => () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    },
    [],
  );

  return {
    health,
    domains,
    domainsLoading,
    domainsError,
    domainId,
    setDomainId,
    scenarios,
    scenariosLoading,
    scenariosError,
    selectedScenarioIds,
    setSelectedScenarioIds,
    selectAllScenarios,
    toggleScenario,
    runCount,
    setRunCount,
    runPhase,
    runError,
    resultWarnings,
    jobs,
    jobsLoading,
    job,
    stats,
    runs,
    replay,
    scorecard,
    scenarioById,
    selectedRun,
    selectedScenario,
    isBusy,
    openRun,
    runSuite,
    selectJob,
    loadJobs,
  };
}
