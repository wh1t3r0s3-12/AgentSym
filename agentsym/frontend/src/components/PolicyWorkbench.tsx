import { useCallback, useEffect, useMemo, useState } from "react";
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
  const [suggestionStatus, setSuggestionStatus] = useState("pending");
  const [selectedSuggestionId, setSelectedSuggestionId] = useState<string | null>(null);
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
        fetchPolicySuggestions(suggestionStatus === "all" ? undefined : suggestionStatus),
        fetchRegressions(buildId),
      ]);
      setRuntimePolicies(learned);
      setDomainPolicies(staticPolicies);
      setSuggestions(pending);
      setSelectedSuggestionId((current) => current ?? pending[0]?.suggestion_id ?? null);
      setRegressions(regs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load policies");
    } finally {
      setBusy(false);
    }
  }, [buildId, domainId, suggestionStatus]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function handleApply(suggestionId: string) {
    setBusy(true);
    setMessage(null);
    try {
      await applyPolicySuggestion(suggestionId, { build_id: buildId, domain_id: domainId });
      setMessage(`Applied ${suggestionId}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Apply failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleDismiss(suggestionId: string) {
    setBusy(true);
    setMessage(null);
    try {
      await dismissPolicySuggestion(suggestionId);
      setMessage(`Dismissed ${suggestionId}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Dismiss failed");
    } finally {
      setBusy(false);
    }
  }

  async function togglePolicy(policyId: string, enabled: boolean) {
    setBusy(true);
    await patchRuntimePolicy(buildId, policyId, { domain_id: domainId, enabled });
    try {
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  const selectedSuggestion = useMemo(
    () =>
      suggestions.find((item) => item.suggestion_id === selectedSuggestionId) ??
      suggestions[0] ??
      null,
    [selectedSuggestionId, suggestions],
  );

  const matchingPolicies = useMemo(() => {
    if (!selectedSuggestion) return [];
    return [...runtimePolicies, ...domainPolicies].filter(
      (policy) => policy.applies_to === selectedSuggestion.capability_id,
    );
  }, [domainPolicies, runtimePolicies, selectedSuggestion]);

  return (
    <section className="policy-workbench">
      <div className="panel-head">
        <div>
          <h2>Policy Workbench</h2>
          <p className="panel-subtitle">Learned runtime policies, domain pack rules, and pending suggestions</p>
        </div>
        <div className="workbench-actions">
          <select value={suggestionStatus} onChange={(event) => setSuggestionStatus(event.target.value)}>
            <option value="pending">pending</option>
            <option value="applied">applied</option>
            <option value="dismissed">dismissed</option>
            <option value="all">all</option>
          </select>
          <button type="button" onClick={() => void refresh()} disabled={busy}>
            Refresh
          </button>
        </div>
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

        <WorkbenchPanel title="Policy review queue" meta={String(suggestions.length)}>
          {suggestions.length === 0 ? (
            <p className="muted empty">No suggestions for this filter.</p>
          ) : (
            <ul className="suggestion-list">
              {suggestions.map((item) => (
                <li
                  key={item.suggestion_id}
                  className={item.suggestion_id === selectedSuggestion?.suggestion_id ? "selected" : ""}
                >
                  <div>
                    <strong>{item.capability_id}</strong>
                    <p>{item.reason}</p>
                    <div className="policy-chip-row">
                      <span className="chip">{item.status}</span>
                      <span className="chip">{item.source_type}</span>
                      {item.build_id && <span className="chip">{item.build_id}</span>}
                    </div>
                  </div>
                  <div className="incident-actions">
                    <button type="button" onClick={() => setSelectedSuggestionId(item.suggestion_id)}>
                      Review
                    </button>
                    <button
                      type="button"
                      className="primary"
                      onClick={() => void handleApply(item.suggestion_id)}
                      disabled={busy || item.status === "applied"}
                    >
                      Apply
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDismiss(item.suggestion_id)}
                      disabled={busy || item.status === "dismissed"}
                    >
                      Dismiss
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </WorkbenchPanel>

        <WorkbenchPanel title="Review details" meta={selectedSuggestion?.status ?? "none"}>
          {selectedSuggestion ? (
            <div className="policy-review-detail">
              <dl className="detail-list">
                <dt>Capability</dt>
                <dd>{selectedSuggestion.capability_id}</dd>
                <dt>Decision</dt>
                <dd>{selectedSuggestion.proposed_decision}</dd>
                <dt>Recovery</dt>
                <dd>{selectedSuggestion.safe_recovery_action || "route_to_human"}</dd>
                <dt>Source</dt>
                <dd>
                  {selectedSuggestion.source_type} / {selectedSuggestion.source_ref}
                </dd>
              </dl>
              <div className="policy-diff">
                <div>
                  <h4>Proposed condition</h4>
                  <pre>{JSON.stringify(selectedSuggestion.proposed_condition, null, 2)}</pre>
                </div>
                <div>
                  <h4>Existing matching policies</h4>
                  {matchingPolicies.length ? (
                    <ul className="compact-list">
                      {matchingPolicies.map((policy) => (
                        <li key={policy.id}>
                          <strong>{policy.decision}</strong> {policy.condition?.field}{" "}
                          {policy.condition?.operator} {String(policy.condition?.value ?? "")}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted empty">No active policy currently covers this capability.</p>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <p className="muted empty">Select a suggestion to review.</p>
          )}
        </WorkbenchPanel>

        <WorkbenchPanel title="Regression candidates" meta={String(regressions.length)}>
          {regressions.length === 0 ? (
            <p className="muted empty">No regressions for this build.</p>
          ) : (
            <ul className="compact-list">
              {regressions.slice(0, 12).map((item) => (
                <li key={item.regression_id}>
                  <strong>{item.regression_id}</strong> - {item.source_ref}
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
