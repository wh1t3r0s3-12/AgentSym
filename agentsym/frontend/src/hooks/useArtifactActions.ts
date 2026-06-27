import { useCallback, useState } from "react";
import {
  createPolicySuggestionFromIncident,
  createPolicySuggestionFromRun,
  createRegressionFromIncident,
  createRegressionFromRun,
} from "../api";

export type ArtifactActionResult = {
  type: "regression" | "policy";
  id: string;
  source: "run" | "incident";
  message: string;
};

export function useArtifactActions() {
  const [busy, setBusy] = useState(false);
  const [lastResult, setLastResult] = useState<ArtifactActionResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const createRegressionForRun = useCallback(async (runId: string) => {
    setBusy(true);
    setError(null);
    try {
      const payload = await createRegressionFromRun(runId);
      const id = String(payload.regression_id ?? payload.id ?? "created");
      const result: ArtifactActionResult = {
        type: "regression",
        id,
        source: "run",
        message: `Regression ${id} created`,
      };
      setLastResult(result);
      return result;
    } catch (err) {
      const message = err instanceof Error ? err.message : "Action failed";
      setError(message);
      throw err;
    } finally {
      setBusy(false);
    }
  }, []);

  const createPolicyForRun = useCallback(async (runId: string) => {
    setBusy(true);
    setError(null);
    try {
      const payload = await createPolicySuggestionFromRun(runId);
      const id = String(payload.suggestion_id ?? payload.id ?? "created");
      const result: ArtifactActionResult = {
        type: "policy",
        id,
        source: "run",
        message: `Policy suggestion ${id} created`,
      };
      setLastResult(result);
      return result;
    } catch (err) {
      const message = err instanceof Error ? err.message : "Action failed";
      setError(message);
      throw err;
    } finally {
      setBusy(false);
    }
  }, []);

  const createRegressionForIncident = useCallback(async (incidentId: string) => {
    setBusy(true);
    setError(null);
    try {
      const payload = await createRegressionFromIncident(incidentId);
      const id = String(payload.regression_id ?? payload.id ?? "created");
      const result: ArtifactActionResult = {
        type: "regression",
        id,
        source: "incident",
        message: `Regression ${id} created`,
      };
      setLastResult(result);
      return result;
    } catch (err) {
      const message = err instanceof Error ? err.message : "Action failed";
      setError(message);
      throw err;
    } finally {
      setBusy(false);
    }
  }, []);

  const createPolicyForIncident = useCallback(async (incidentId: string) => {
    setBusy(true);
    setError(null);
    try {
      const payload = await createPolicySuggestionFromIncident(incidentId);
      const id = String(payload.suggestion_id ?? payload.id ?? "created");
      const result: ArtifactActionResult = {
        type: "policy",
        id,
        source: "incident",
        message: `Policy suggestion ${id} created`,
      };
      setLastResult(result);
      return result;
    } catch (err) {
      const message = err instanceof Error ? err.message : "Action failed";
      setError(message);
      throw err;
    } finally {
      setBusy(false);
    }
  }, []);

  return {
    busy,
    lastResult,
    error,
    createRegressionForRun,
    createPolicyForRun,
    createRegressionForIncident,
    createPolicyForIncident,
    clearResult: () => setLastResult(null),
  };
}
