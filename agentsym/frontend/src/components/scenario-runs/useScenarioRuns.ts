import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createSimulationJob,
  fetchDomains,
  fetchHealth,
  fetchJobRuns,
  fetchJobStats,
  fetchScenarios,
  fetchSimulationReplay,
  runSimulationJob,
  type DomainSummary,
  type ScenarioSummary,
  type SimulationJob,
  type SimulationReplayResponse,
  type SimulationRun,
  type SimulationStats,
} from "../../api";
import { normalizeDomains, normalizeScenarios, scenarioLookup, type RunPhase } from "./helpers";

export function useScenarioRuns() {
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

  const [job, setJob] = useState<SimulationJob | null>(null);
  const [stats, setStats] = useState<SimulationStats | null>(null);
  const [runs, setRuns] = useState<SimulationRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [replay, setReplay] = useState<SimulationReplayResponse | null>(null);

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

  const openRun = useCallback(async (run: SimulationRun) => {
    setSelectedRunId(run.id);
    setReplay(await fetchSimulationReplay(run.id));
  }, []);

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

    try {
      const created = await createSimulationJob({
        domain_id: domainId,
        scenario_ids: selectedScenarioIds,
        run_count: Math.max(1, Math.min(100, runCount)),
      });
      setJob(created);

      setRunPhase("running");
      const finished = await runSimulationJob(created.id);
      setJob(finished);

      setRunPhase("loading-results");
      const [statsResult, runsResult] = await Promise.allSettled([
        fetchJobStats(finished.id),
        fetchJobRuns(finished.id),
      ]);

      const warnings: string[] = [];
      if (statsResult.status === "fulfilled") setStats(statsResult.value);
      else warnings.push(`Stats unavailable: ${statsResult.reason}`);

      if (runsResult.status === "fulfilled") {
        setRuns(runsResult.value);
        if (runsResult.value[0]) await openRun(runsResult.value[0]);
      } else {
        warnings.push(`Runs unavailable: ${runsResult.reason}`);
      }
      setResultWarnings(warnings);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Scenario suite run failed");
    } finally {
      setRunPhase("idle");
    }
  }, [domainId, openRun, runCount, selectedScenarioIds]);

  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  useEffect(() => {
    void loadScenarios(domainId);
    setJob(null);
    setStats(null);
    setRuns([]);
    setSelectedRunId(null);
    setReplay(null);
    setRunError(null);
    setResultWarnings([]);
  }, [domainId, loadScenarios]);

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
    job,
    stats,
    runs,
    replay,
    scenarioById,
    selectedRun,
    selectedScenario,
    isBusy,
    openRun,
    runSuite,
  };
}
