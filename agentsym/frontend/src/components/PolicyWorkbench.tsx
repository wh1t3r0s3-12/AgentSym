import { useCallback, useEffect, useState } from "react";
import {
  applyPolicySuggestion,
  dismissPolicySuggestion,
  fetchDomainPolicies,
  fetchPolicySuggestions,
  fetchRegressions,
  fetchRuntimePolicies,
  patchRuntimePolicy,
  type PolicySuggestion,
  type RegressionCandidate,
  type RuntimePolicy,
} from "../api";

type Props = {
  buildId: string;
  domainId: string;
};

export default function PolicyWorkbench({ buildId, domainId }: Props) {
  const [runtimePolicies, setRuntimePolicies] = useState<RuntimePolicy[]>([]);
  const [domainPolicies, setDomainPolicies] = useState<RuntimePolicy[]>([]);
  const [suggestions, setSuggestions] = useState<PolicySuggestion[]>([]);
  const [regressions, setRegressions] = useState<RegressionCandidate[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!buildId || !domainId) return;
    setBusy(true);
    setError(null);
    try {
      const [learned, staticPolicies, pending, regs] = await Promise.all([
        fetchRuntimePolicies(buildId, domainId),
        fetchDomainPolicies(domainId),
        fetchPolicySuggestions("pending"),
        fetchRegressions(buildId),
      ]);
      setRuntimePolicies(learned);
      setDomainPolicies(staticPolicies);
      setSuggestions(pending);
      setRegressions(regs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load policies");
    } finally {
      setBusy(false);
    }
  }, [buildId, domainId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function handleApply(suggestionId: string) {
    setMessage(null);
    try {
      await applyPolicySuggestion(suggestionId, { build_id: buildId, domain_id: domainId });
      setMessage(`Applied ${suggestionId}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Apply failed");
    }
  }

  async function handleDismiss(suggestionId: string) {
    setMessage(null);
    try {
      await dismissPolicySuggestion(suggestionId);
      setMessage(`Dismissed ${suggestionId}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Dismiss failed");
    }
  }

  async function togglePolicy(policyId: string, enabled: boolean) {
    await patchRuntimePolicy(buildId, policyId, { domain_id: domainId, enabled });
    await refresh();
  }

  return (
    <section className="policy-workbench">
      <div className="panel-head">
        <div>
          <h2>Policy Workbench</h2>
          <p className="panel-subtitle">Learned runtime policies, domain pack rules, and pending suggestions</p>
        </div>
        <button type="button" onClick={() => void refresh()} disabled={busy}>
          Refresh
        </button>
      </div>

      {error && <p className="banner error">{error}</p>}
      {message && <p className="banner success">{message}</p>}

      <div className="workbench-grid">
        <WorkbenchPanel title="Active learned policies" meta={String(runtimePolicies.length)}>
          <PolicyTable
            policies={runtimePolicies}
            source="learned"
            onToggle={(id, enabled) => void togglePolicy(id, enabled)}
          />
        </WorkbenchPanel>

        <WorkbenchPanel title="Domain pack policies" meta={String(domainPolicies.length)}>
          <PolicyTable policies={domainPolicies} source="domain" />
        </WorkbenchPanel>

        <WorkbenchPanel title="Pending suggestions" meta={String(suggestions.length)}>
          {suggestions.length === 0 ? (
            <p className="muted empty">No pending suggestions.</p>
          ) : (
            <ul className="suggestion-list">
              {suggestions.map((item) => (
                <li key={item.suggestion_id}>
                  <div>
                    <strong>{item.capability_id}</strong>
                    <p>{item.reason}</p>
                  </div>
                  <div className="incident-actions">
                    <button type="button" className="primary" onClick={() => void handleApply(item.suggestion_id)}>
                      Apply
                    </button>
                    <button type="button" onClick={() => void handleDismiss(item.suggestion_id)}>
                      Dismiss
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </WorkbenchPanel>

        <WorkbenchPanel title="Regression candidates" meta={String(regressions.length)}>
          {regressions.length === 0 ? (
            <p className="muted empty">No regressions for this build.</p>
          ) : (
            <ul className="compact-list">
              {regressions.slice(0, 12).map((item) => (
                <li key={item.regression_id}>
                  <strong>{item.regression_id}</strong> — {item.source_ref}
                </li>
              ))}
            </ul>
          )}
        </WorkbenchPanel>
      </div>
    </section>
  );
}

function WorkbenchPanel({
  title,
  meta,
  children,
}: {
  title: string;
  meta: string;
  children: React.ReactNode;
}) {
  return (
    <article className="control-panel">
      <div className="panel-head">
        <h3>{title}</h3>
        <span className="count">{meta}</span>
      </div>
      {children}
    </article>
  );
}

function PolicyTable({
  policies,
  source,
  onToggle,
}: {
  policies: RuntimePolicy[];
  source: "learned" | "domain";
  onToggle?: (policyId: string, enabled: boolean) => void;
}) {
  if (policies.length === 0) {
    return <p className="muted empty">None loaded.</p>;
  }
  return (
    <table className="round-table">
      <thead>
        <tr>
          <th>Tool</th>
          <th>Decision</th>
          <th>Condition</th>
          <th>Source</th>
          {onToggle && <th>Enabled</th>}
        </tr>
      </thead>
      <tbody>
        {policies.map((policy) => (
          <tr key={policy.id ?? policy.name}>
            <td>{policy.applies_to}</td>
            <td>{policy.decision}</td>
            <td>{policy.condition?.field ?? policy.name}</td>
            <td>{source}</td>
            {onToggle && (
              <td>
                <button
                  type="button"
                  onClick={() => onToggle(String(policy.id), !(policy.enabled ?? true))}
                >
                  {(policy.enabled ?? true) ? "Disable" : "Enable"}
                </button>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
