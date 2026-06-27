import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchHealth,
  fetchTools,
  runAgentSequence,
  type PlannedCall,
  type SequenceResponse,
  type ToolMeta,
} from "../api";
import { DEMO_PRESETS, DOMAINS } from "../demoPresets";

function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

function inputType(input: ToolMeta["inputs"][string]): string {
  if (typeof input === "string") return input;
  return String(input.type ?? "string");
}

function defaultArgValue(type: string): unknown {
  if (type === "number" || type === "integer") return 0;
  if (type === "boolean") return false;
  if (type === "object") return {};
  if (type === "array") return [];
  return "";
}

function buildDefaultArgs(tool: ToolMeta): Record<string, unknown> {
  const args: Record<string, unknown> = {};
  for (const [name, spec] of Object.entries(tool.inputs)) {
    args[name] = defaultArgValue(inputType(spec));
  }
  return args;
}

function decisionClass(decision?: string | null, ok?: boolean): string {
  if (!ok) return "badge badge-error";
  if (decision === "block") return "badge badge-block";
  if (decision === "escalate") return "badge badge-escalate";
  if (decision === "allow") return "badge badge-allow";
  return "badge";
}

function formatJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

export default function FakeAgentDemo() {
  const [backendStatus, setBackendStatus] = useState("checking...");
  const [domainId, setDomainId] = useState<(typeof DOMAINS)[number]["id"]>("finance_ap");
  const [tools, setTools] = useState<ToolMeta[]>([]);
  const [toolsLoading, setToolsLoading] = useState(false);
  const [toolsError, setToolsError] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlannedCall[]>([]);
  const [runId, setRunId] = useState("ui-demo-run");
  const [demoPolicy, setDemoPolicy] = useState(true);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<SequenceResponse | null>(null);
  const [selectedTool, setSelectedTool] = useState<string | null>(null);
  const [toolFilter, setToolFilter] = useState("");

  useEffect(() => {
    fetchHealth()
      .then((data) => setBackendStatus(`${data.status} (${data.service})`))
      .catch((err: Error) => setBackendStatus(`offline — ${err.message}`));
  }, []);

  const loadTools = useCallback(async (domain: string) => {
    setToolsLoading(true);
    setToolsError(null);
    try {
      const data = await fetchTools(domain);
      setTools(data);
    } catch (err) {
      setTools([]);
      setToolsError(err instanceof Error ? err.message : "Failed to load tools");
    } finally {
      setToolsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTools(domainId);
  }, [domainId, loadTools]);

  const toolMap = useMemo(() => new Map(tools.map((t) => [t.name, t])), [tools]);

  const filteredTools = useMemo(() => {
    const q = toolFilter.trim().toLowerCase();
    if (!q) return tools;
    return tools.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        (t.category ?? "").toLowerCase().includes(q),
    );
  }, [tools, toolFilter]);

  const domainPresets = useMemo(
    () => DEMO_PRESETS.filter((p) => p.domain_id === domainId),
    [domainId],
  );

  function addToolToPlan(toolName: string) {
    const tool = toolMap.get(toolName);
    if (!tool) return;
    setPlan((prev) => [
      ...prev,
      {
        id: uid(),
        tool: tool.name,
        label: tool.description || tool.name,
        args: buildDefaultArgs(tool),
      },
    ]);
    setSelectedTool(toolName);
    setOutcome(null);
  }

  function loadPreset(presetId: string) {
    const preset = DEMO_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    setDomainId(preset.domain_id);
    setPlan(
      preset.calls.map((call) => ({
        id: uid(),
        tool: call.tool,
        label: call.label,
        args: call.args,
        dry_run: call.dry_run,
      })),
    );
    setRunId(`ui-${preset.id}`);
    setOutcome(null);
  }

  function updateCallArgs(callId: string, argsJson: string) {
    try {
      const parsed = JSON.parse(argsJson) as Record<string, unknown>;
      setPlan((prev) =>
        prev.map((call) => (call.id === callId ? { ...call, args: parsed } : call)),
      );
      setRunError(null);
    } catch {
      setRunError("Invalid JSON in one of the argument editors.");
    }
  }

  function removeCall(callId: string) {
    setPlan((prev) => prev.filter((call) => call.id !== callId));
  }

  function moveCall(callId: string, direction: -1 | 1) {
    setPlan((prev) => {
      const index = prev.findIndex((call) => call.id === callId);
      if (index < 0) return prev;
      const next = index + direction;
      if (next < 0 || next >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(next, 0, item);
      return copy;
    });
  }

  async function runFakeAgent() {
    if (plan.length === 0) {
      setRunError("Add at least one tool call to the agent plan.");
      return;
    }
    setRunning(true);
    setRunError(null);
    setOutcome(null);
    try {
      const response = await runAgentSequence(runId, {
        domain_id: domainId,
        demo_policy: demoPolicy,
        calls: plan.map((call) => ({
          tool: call.tool,
          args: call.args,
          dry_run: call.dry_run ?? false,
          label: call.label,
          rationale: call.rationale,
        })),
      });
      setOutcome(response);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Run failed");
    } finally {
      setRunning(false);
    }
  }

  const selectedMeta = selectedTool ? toolMap.get(selectedTool) : null;

  return (
    <div className="demo">
      <header className="demo-header">
        <div>
          <p className="eyebrow">Person B — Fake Tool Demo</p>
          <h1>Fake Agent Playground</h1>
          <p className="subtitle">
            Browse available tools, build an ordered plan, and watch a scripted agent execute
            each call through the gateway.
          </p>
        </div>
        <div className="backend-pill">
          <span className="dot" />
          Backend: {backendStatus}
        </div>
      </header>

      <section className="controls">
        <label>
          Domain
          <select
            value={domainId}
            onChange={(e) => {
              setDomainId(e.target.value as (typeof DOMAINS)[number]["id"]);
              setPlan([]);
              setOutcome(null);
            }}
          >
            {DOMAINS.map((d) => (
              <option key={d.id} value={d.id}>
                {d.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          Run ID
          <input value={runId} onChange={(e) => setRunId(e.target.value)} />
        </label>

        <label>
          Preset flow
          <select defaultValue="" onChange={(e) => e.target.value && loadPreset(e.target.value)}>
            <option value="" disabled>
              Load a scripted flow…
            </option>
            {domainPresets.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.title}
              </option>
            ))}
          </select>
        </label>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={demoPolicy}
            onChange={(e) => setDemoPolicy(e.target.checked)}
          />
          Demo safety policies (block bank changes &amp; internal-note leakage)
        </label>

        <button className="primary" disabled={running || plan.length === 0} onClick={() => void runFakeAgent()}>
          {running ? "Running…" : `Run fake agent (${plan.length} steps)`}
        </button>
      </section>

      {runError && <p className="banner error">{runError}</p>}

      <div className="demo-grid">
        <section className="panel">
          <div className="panel-head">
            <h2>Available tools</h2>
            <span className="count">{tools.length}</span>
          </div>
          <input
            className="filter"
            placeholder="Filter tools…"
            value={toolFilter}
            onChange={(e) => setToolFilter(e.target.value)}
          />
          {toolsLoading && <p className="muted">Loading tools…</p>}
          {toolsError && <p className="banner error">{toolsError}</p>}
          <div className="tool-list">
            {filteredTools.map((tool) => (
              <button
                key={tool.name}
                type="button"
                className={`tool-card ${selectedTool === tool.name ? "selected" : ""}`}
                onClick={() => {
                  setSelectedTool(tool.name);
                  addToolToPlan(tool.name);
                }}
              >
                <div className="tool-card-top">
                  <code>{tool.name}</code>
                  <span className={`risk risk-${tool.risk_level}`}>{tool.risk_level}</span>
                </div>
                <p>{tool.description}</p>
                <div className="chips">
                  {Object.keys(tool.inputs).map((arg) => (
                    <span key={arg} className="chip">
                      {arg}
                    </span>
                  ))}
                </div>
              </button>
            ))}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Agent plan</h2>
            <span className="count">{plan.length} steps</span>
          </div>
          {plan.length === 0 ? (
            <p className="muted empty">
              Click a tool on the left to add it here, or load a preset flow above.
            </p>
          ) : (
            <div className="plan-list">
              {plan.map((call, index) => (
                <article key={call.id} className="plan-step">
                  <div className="plan-step-head">
                    <span className="step-num">{index + 1}</span>
                    <div>
                      <strong>{call.tool}</strong>
                      {call.dry_run && <span className="badge badge-dry">dry-run</span>}
                      <p>{call.label}</p>
                    </div>
                    <div className="plan-actions">
                      <button type="button" onClick={() => moveCall(call.id, -1)} disabled={index === 0}>
                        ↑
                      </button>
                      <button
                        type="button"
                        onClick={() => moveCall(call.id, 1)}
                        disabled={index === plan.length - 1}
                      >
                        ↓
                      </button>
                      <button type="button" onClick={() => removeCall(call.id)}>
                        ✕
                      </button>
                    </div>
                  </div>
                  <label>
                    Args (JSON)
                    <textarea
                      rows={4}
                      defaultValue={formatJson(call.args)}
                      onBlur={(e) => updateCallArgs(call.id, e.target.value)}
                    />
                  </label>
                </article>
              ))}
            </div>
          )}

          {selectedMeta && (
            <div className="tool-detail">
              <h3>Selected: {selectedMeta.name}</h3>
              <p>{selectedMeta.description}</p>
              <pre>{formatJson(selectedMeta.inputs)}</pre>
              {selectedMeta.effects.length > 0 && (
                <p className="muted">Effects: {selectedMeta.effects.join(", ")}</p>
              )}
            </div>
          )}
        </section>

        <section className="panel panel-wide">
          <div className="panel-head">
            <h2>Execution output</h2>
            {outcome && (
              <span className="count">
                {String(outcome.summary.allowed ?? 0)} allowed ·{" "}
                {String(outcome.summary.blocked ?? 0)} blocked ·{" "}
                {String(outcome.summary.errors ?? 0)} errors
              </span>
            )}
          </div>

          {!outcome ? (
            <p className="muted empty">Run the fake agent to see step-by-step results here.</p>
          ) : (
            <>
              <div className="summary-card">
                <h3>Run summary</h3>
                <pre>{formatJson(outcome.summary)}</pre>
              </div>

              <div className="results-list">
                {outcome.results.map((result, index) => (
                  <article key={`${result.tool}-${index}`} className="result-step">
                    <div className="result-head">
                      <span className="step-num">{index + 1}</span>
                      <code>{result.tool}</code>
                      <span className={decisionClass(result.decision, result.ok)}>
                        {result.ok ? result.decision ?? "ok" : "error"}
                      </span>
                      {result.dry_run && <span className="badge badge-dry">dry-run</span>}
                      {result.risk_level && <span className="chip">{result.risk_level} risk</span>}
                    </div>

                    {result.reason && <p className="reason">{result.reason}</p>}
                    {result.error && <p className="banner error inline">{result.error}</p>}

                    {result.result && Object.keys(result.result).length > 0 && (
                      <details open>
                        <summary>Tool result</summary>
                        <pre>{formatJson(result.result)}</pre>
                      </details>
                    )}

                    {result.state_diff && result.state_diff.length > 0 && (
                      <details>
                        <summary>State diff ({result.state_diff.length})</summary>
                        <pre>{formatJson(result.state_diff)}</pre>
                      </details>
                    )}

                    {result.state_patch &&
                      Object.keys(result.state_patch).length > 0 && (
                        <details>
                          <summary>State patch</summary>
                          <pre>{formatJson(result.state_patch)}</pre>
                        </details>
                      )}

                    {result.evidence && result.evidence.length > 0 && (
                      <details>
                        <summary>Evidence</summary>
                        <pre>{formatJson(result.evidence)}</pre>
                      </details>
                    )}
                  </article>
                ))}
              </div>

              {outcome.final_diff.length > 0 && (
                <div className="summary-card">
                  <h3>Final cumulative diff</h3>
                  <pre>{formatJson(outcome.final_diff)}</pre>
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
