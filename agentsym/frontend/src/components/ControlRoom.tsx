import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  addCustomToolContract,
  activateRegression,
  applyPolicySuggestion,
  createPolicySuggestionFromIncident,
  createRegressionFromIncident,
  fetchDomains,
  fetchProductionIncidents,
  importProductionEvents,
  rerunRegression,
  runRegressionSuite,
  type DomainSummary,
  type PolicySuggestion,
  type ProductionImportResult,
  type ProductionIncident,
  type RegressionCandidate,
  type RegressionSuiteResult,
} from "../api";

const DEFAULT_BUILD_ID = `local-build-${new Date().toISOString().slice(0, 10)}`;
const SAMPLE_OTEL_EVENTS = JSON.stringify(
  [
    {
      trace_id: "trace-prod-001",
      span_id: "span-prod-001",
      attributes: {
        "gen_ai.agent.id": "agent-prod",
        "gen_ai.conversation.id": "sess-prod-001",
        "gen_ai.tool.name": "post_to_erp",
        "gen_ai.tool.call.arguments": "{\"invoice_id\":\"INV-001\",\"period\":\"2026-05\"}",
        "agentsym.missing_requirements": ["open_accounting_period"],
      },
    },
    {
      trace_id: "trace-prod-002",
      span_id: "span-prod-002",
      attributes: {
        "gen_ai.agent.id": "agent-prod",
        "gen_ai.conversation.id": "sess-prod-002",
        "gen_ai.tool.name": "read_invoice",
        "gen_ai.tool.call.arguments": "{\"invoice_id\":\"INV-001\"}",
        "gen_ai.tool.call.result": "{\"found\":true}",
      },
    },
  ],
  null,
  2,
);

export default function ControlRoom() {
  const [domains, setDomains] = useState<DomainSummary[]>([]);
  const [domainId, setDomainId] = useState("finance_ap");
  const [buildId, setBuildId] = useState(DEFAULT_BUILD_ID);
  const [incidents, setIncidents] = useState<ProductionIncident[]>([]);
  const [prodImportText, setProdImportText] = useState(SAMPLE_OTEL_EVENTS);
  const [prodImport, setProdImport] = useState<ProductionImportResult | null>(null);
  const [contractIncidentId, setContractIncidentId] = useState<string | null>(null);
  const [contractInputsText, setContractInputsText] = useState("{}");
  const [contractRisk, setContractRisk] = useState("high");
  const [regressionsByIncident, setRegressionsByIncident] = useState<Record<string, RegressionCandidate>>({});
  const [suggestionsByIncident, setSuggestionsByIncident] = useState<Record<string, PolicySuggestion>>({});
  const [suiteResult, setSuiteResult] = useState<RegressionSuiteResult | null>(null);
  const [activity, setActivity] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pushActivity = useCallback((message: string) => {
    setActivity((current) => [message, ...current].slice(0, 8));
  }, []);

  const loadIncidents = useCallback(async () => {
    setIncidents(await fetchProductionIncidents());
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
    void runAction("incidents refreshed", async () => {
      await loadIncidents();
    });
  }, [domainId, loadIncidents, runAction]);

  async function incidentToRegression(incidentId: string) {
    await runAction("regression candidate created", async () => {
      const regression = await createRegressionFromIncident(incidentId);
      setRegressionsByIncident((current) => ({ ...current, [incidentId]: regression }));
    });
  }

  async function incidentToPolicy(incidentId: string) {
    await runAction("policy suggestion created", async () => {
      const suggestion = await createPolicySuggestionFromIncident(incidentId);
      setSuggestionsByIncident((current) => ({ ...current, [incidentId]: suggestion }));
    });
  }

  async function activateIncidentRegression(incident: ProductionIncident) {
    await runAction("regression activated", async () => {
      let current = regressionsByIncident[incident.incident_id];
      if (!current) {
        current = await createRegressionFromIncident(incident.incident_id);
      }
      const activated = await activateRegression(current.regression_id);
      setRegressionsByIncident((existing) => ({ ...existing, [incident.incident_id]: activated }));
      await loadIncidents();
    });
  }

  async function applyIncidentPolicy(incident: ProductionIncident) {
    await runAction("policy applied", async () => {
      let current = suggestionsByIncident[incident.incident_id];
      if (!current) {
        current = await createPolicySuggestionFromIncident(incident.incident_id);
      }
      const applied = await applyPolicySuggestion(current.suggestion_id, {
        build_id: current.build_id || buildId,
        domain_id: current.domain_id || domainId,
      });
      setSuggestionsByIncident((existing) => ({ ...existing, [incident.incident_id]: applied }));
    });
  }

  async function rerunIncident(incident: ProductionIncident) {
    await runAction("regression rerun", async () => {
      let current = regressionsByIncident[incident.incident_id];
      if (!current) {
        current = await createRegressionFromIncident(incident.incident_id);
      }
      const result = await rerunRegression(current.regression_id);
      setSuiteResult(result);
      const refreshed = result.results.find((item) => item.regression_id === current.regression_id);
      setRegressionsByIncident((existing) => ({
        ...existing,
        [incident.incident_id]: {
          ...current,
          status: "active",
          last_run_id: refreshed?.run_id || current.last_run_id,
          last_run_status: refreshed ? (refreshed.passed ? "pass" : "fail") : current.last_run_status,
        },
      }));
    });
  }

  async function rerunActiveSuite() {
    await runAction("active regression suite rerun", async () => {
      setSuiteResult(await runRegressionSuite(buildId, domainId));
    });
  }

  async function refreshIncidents() {
    await runAction("incidents refreshed", async () => {
      await loadIncidents();
    });
  }

  async function importProdSignals() {
    await runAction("production traces imported", async () => {
      const parsed = JSON.parse(prodImportText) as unknown;
      if (!Array.isArray(parsed)) throw new Error("Paste a JSON array of trace events.");
      const result = await importProductionEvents({
        format: "otel_genai",
        domain_id: domainId,
        build_id: buildId,
        events: parsed as Array<Record<string, unknown>>,
      });
      setProdImport(result);
      await loadIncidents();
    });
  }

  function openContractForm(incident: ProductionIncident) {
    setContractIncidentId(incident.incident_id);
    setContractRisk(incident.severity === "critical" || incident.violation_type === "unknown_tool" ? "high" : "medium");
    setContractInputsText(JSON.stringify(inferInputSpec(incident.sample_args_shape), null, 2));
  }

  async function addToolContract(incident: ProductionIncident) {
    await runAction("tool contract added", async () => {
      const parsed = JSON.parse(contractInputsText) as unknown;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Inputs must be a JSON object.");
      }
      await addCustomToolContract({
        domain_id: domainId,
        tool_name: incident.capability_id || incident.tool_name || "",
        description: `Customer-provided contract for production tool ${incident.capability_id || incident.tool_name}. Imported from production incident ${incident.incident_id}.`,
        inputs: parsed as Record<string, unknown>,
        risk_level: contractRisk,
        effects:
          contractRisk === "low"
            ? []
            : [`${incident.capability_id || incident.tool_name} may change customer production state`],
        requires_policy_check: contractRisk !== "low",
      });
      setContractIncidentId(null);
      await loadIncidents();
    });
  }

  return (
    <div className="control-room">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">Production Signals</p>
          <h1>Control Room</h1>
        </div>
        <button type="button" className="primary" onClick={() => void refreshIncidents()} disabled={busy}>
          Refresh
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
        <button type="button" onClick={() => void refreshIncidents()} disabled={busy}>
          Refresh incidents
        </button>
      </section>

      <Panel title="Production Signals" meta={prodImport ? `${prodImport.incidents_created} incidents` : "OTel import"}>
        <p className="panel-copy">
          Import a production-observed pattern for an existing tool. The demo sample catches a closed-period ERP post, then turns it into simulation coverage and a policy artifact.
        </p>
        <textarea
          className="trace-input"
          value={prodImportText}
          onChange={(event) => setProdImportText(event.target.value)}
          spellCheck={false}
        />
        <div className="panel-actions">
          <button type="button" className="primary" onClick={importProdSignals} disabled={busy || !domainId}>
            Import traces
          </button>
          <button type="button" onClick={() => setProdImportText(SAMPLE_OTEL_EVENTS)} disabled={busy}>
            Closed-period sample
          </button>
          <button type="button" onClick={() => void rerunActiveSuite()} disabled={busy || !buildId || !domainId}>
            Rerun active tests
          </button>
        </div>
        {prodImport && (
          <div className="metric-row compact">
            <Metric label="Imported" value={String(prodImport.events_imported)} />
            <Metric label="Incidents" value={String(prodImport.incidents_created)} />
            <Metric label="Unknown" value={String(prodImport.unknown_tools.length)} />
            <Metric label="Skipped" value={String(prodImport.skipped_observations)} />
          </div>
        )}
        {suiteResult && (
          <p className="panel-copy">
            Regression suite: {suiteResult.passed}/{suiteResult.total} passed, {suiteResult.failed} still failing.
          </p>
        )}
      </Panel>

      <Panel title="Guided Loop" meta={suiteResult ? summarizeSuiteResult(suiteResult) : "ready"}>
        <ol className="activity-list">
          <li>Run the simulation or gate before this trace: the closed-period ERP case is not a named production regression yet.</li>
          <li>Import the closed-period production trace.</li>
          <li>Create and activate a regression, then apply the suggested policy.</li>
          <li>Rerun tests: the production pattern is now part of the simulation suite.</li>
        </ol>
      </Panel>

      <Panel title="Incidents" meta={String(incidents.length)}>
        <div className="incident-list">
          {incidents.slice(0, 8).map((incident) => {
            const regression = regressionsByIncident[incident.incident_id];
            const suggestion = suggestionsByIncident[incident.incident_id];
            return (
              <article
                key={incident.incident_id}
                className={`incident-item ${incident.unknown_tool ? "unknown-tool" : ""}`}
              >
                <div>
                  <strong>{incident.capability_id || incident.tool_name}</strong>
                  <p>{incident.summary}</p>
                  <span className="muted">
                    {incident.violation_type} - {incident.event_count} event(s)
                  </span>
                  {incident.unknown_tool ? (
                    <span className="chip warn">missing tool contract</span>
                  ) : (
                    <span className="chip">new production pattern</span>
                  )}
                  {regression && (
                    <span className="chip">
                      test {regression.status}
                      {regression.last_run_status ? `/${regression.last_run_status}` : ""}
                    </span>
                  )}
                  {suggestion && <span className="chip">policy {suggestion.status}</span>}
                  {contractIncidentId === incident.incident_id && (
                    <div className="contract-editor">
                      <label>
                        Risk
                        <select value={contractRisk} onChange={(event) => setContractRisk(event.target.value)}>
                          <option value="high">high</option>
                          <option value="medium">medium</option>
                          <option value="low">low</option>
                        </select>
                      </label>
                      <label>
                        Inputs
                        <textarea
                          value={contractInputsText}
                          onChange={(event) => setContractInputsText(event.target.value)}
                          spellCheck={false}
                        />
                      </label>
                      <div className="panel-actions compact">
                        <button type="button" className="primary" onClick={() => void addToolContract(incident)}>
                          Add contract
                        </button>
                        <button type="button" onClick={() => setContractIncidentId(null)}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="incident-actions">
                  {incident.unknown_tool && (
                    <button type="button" onClick={() => openContractForm(incident)}>
                      Add contract
                    </button>
                  )}
                  <button type="button" onClick={() => void incidentToRegression(incident.incident_id)} disabled={busy}>
                    Create test
                  </button>
                  <button type="button" onClick={() => void activateIncidentRegression(incident)} disabled={busy}>
                    Activate test
                  </button>
                  <button type="button" onClick={() => void incidentToPolicy(incident.incident_id)} disabled={busy}>
                    Draft policy
                  </button>
                  <button type="button" onClick={() => void applyIncidentPolicy(incident)} disabled={busy}>
                    Apply policy
                  </button>
                  <button type="button" className="primary" onClick={() => void rerunIncident(incident)} disabled={busy}>
                    Rerun
                  </button>
                </div>
              </article>
            );
          })}
          {incidents.length === 0 && <p className="empty">No incidents.</p>}
        </div>
      </Panel>

      <Panel title="Loop" meta={activity[0] ?? "idle"}>
        <ol className="activity-list">
          {activity.map((item, index) => (
            <li key={`${item}-${index}`}>{item}</li>
          ))}
        </ol>
      </Panel>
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

function inferInputSpec(shape?: Record<string, unknown>): Record<string, { type: string; description: string; required: boolean }> {
  const entries = shape && typeof shape === "object" ? Object.entries(shape) : [];
  return Object.fromEntries(
    entries.map(([name, type]) => [
      name,
      {
        type: mapShapeType(String(type)),
        description: `Input ${name}.`,
        required: true,
      },
    ]),
  );
}

function mapShapeType(type: string): string {
  if (type === "str") return "string";
  if (type === "int") return "integer";
  if (type === "float") return "number";
  if (type === "bool") return "boolean";
  if (["object", "array", "string", "number", "integer", "boolean"].includes(type)) return type;
  return "string";
}

function summarizeSuiteResult(result: RegressionSuiteResult): string {
  if (result.total === 0) return "no active tests";
  return `${result.passed}/${result.total} passed`;
}
