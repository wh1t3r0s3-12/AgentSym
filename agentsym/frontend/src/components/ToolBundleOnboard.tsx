import { useState } from "react";
import {
  checkToolBundle,
  fetchToolBundleCapabilities,
  fetchToolBundleCoverage,
  generateBundleSimulation,
  listToolBundles,
  importToolBundle,
  onboardAgentBoundary,
  type BundleSimulationResult,
} from "../api";

export default function ToolBundleOnboard() {
  const [bundleId, setBundleId] = useState("demo-bundle");
  const [serverUrl, setServerUrl] = useState("http://127.0.0.1:9000");
  const [schemaSource, setSchemaSource] = useState("mcp");
  const [schemaPaste, setSchemaPaste] = useState('{"tools":[]}');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bundles, setBundles] = useState<Array<{ bundle_id: string }>>([]);
  const [checks, setChecks] = useState<Record<string, unknown> | null>(null);
  const [capabilities, setCapabilities] = useState<unknown>(null);
  const [coverage, setCoverage] = useState<unknown>(null);
  const [onboardResult, setOnboardResult] = useState<Record<string, unknown> | null>(null);
  const [simResult, setSimResult] = useState<BundleSimulationResult | null>(null);

  async function runImport() {
    setBusy(true);
    setError(null);
    try {
      let payload: Record<string, unknown>;
      try {
        payload = JSON.parse(schemaPaste) as Record<string, unknown>;
      } catch {
        throw new Error("Schema paste must be valid JSON");
      }
      await importToolBundle({
        bundle_id: bundleId,
        source_type: schemaSource,
        source: payload,
        description: `Imported from ${schemaSource}`,
      });
      setBundles(await listToolBundles());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }

  async function runOnboard() {
    setBusy(true);
    setError(null);
    try {
      const result = await onboardAgentBoundary({
        bundle_id: bundleId,
        server_url: serverUrl,
      });
      setOnboardResult(result);
      const [checkResult, caps, cov] = await Promise.all([
        checkToolBundle(bundleId, { live_check: true }),
        fetchToolBundleCapabilities(bundleId),
        fetchToolBundleCoverage(bundleId),
      ]);
      setChecks(checkResult);
      setCapabilities(caps);
      setCoverage(cov);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Onboard failed");
    } finally {
      setBusy(false);
    }
  }

  async function runGenerateSimulation() {
    setBusy(true);
    setError(null);
    try {
      // Promote the onboarded bundle into a runnable domain (scenarios + handlers).
      const result = await generateBundleSimulation(bundleId);
      setSimResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Generate simulation failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="tool-onboard">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">Customer onboarding</p>
          <h1>Tool Bundle Onboard</h1>
          <p className="subtitle">
            Import OpenAPI/MCP tool schemas, run boundary checks, and preview capability coverage — no domain YAML
            required.
          </p>
        </div>
      </header>

      {error && <p className="banner error">{error}</p>}

      <section className="control-band">
        <label>
          Bundle id
          <input value={bundleId} onChange={(e) => setBundleId(e.target.value)} />
        </label>
        <label>
          Server URL
          <input value={serverUrl} onChange={(e) => setServerUrl(e.target.value)} />
        </label>
        <label>
          Schema format
          <select value={schemaSource} onChange={(e) => setSchemaSource(e.target.value)}>
            <option value="mcp">MCP tools/list</option>
            <option value="openai">OpenAI functions</option>
            <option value="openapi">OpenAPI</option>
          </select>
        </label>
      </section>

      <label className="full-width">
        Schema JSON
        <textarea rows={8} value={schemaPaste} onChange={(e) => setSchemaPaste(e.target.value)} />
      </label>

      <div className="inline-form">
        <button type="button" className="primary" disabled={busy} onClick={() => void runImport()}>
          Import bundle
        </button>
        <button type="button" disabled={busy} onClick={() => void runOnboard()}>
          Run onboard checks
        </button>
        <button type="button" disabled={busy} onClick={() => void runGenerateSimulation()}>
          Make runnable (generate simulation)
        </button>
      </div>

      {bundles.length > 0 && (
        <section className="control-panel">
          <h2>Registered bundles</h2>
          <pre>{JSON.stringify(bundles, null, 2)}</pre>
        </section>
      )}

      {onboardResult && (
        <section className="control-panel">
          <h2>Onboard result</h2>
          <pre>{JSON.stringify(onboardResult, null, 2)}</pre>
        </section>
      )}

      {checks && (
        <section className="control-panel">
          <h2>Connection checks</h2>
          <pre>{JSON.stringify(checks, null, 2)}</pre>
        </section>
      )}

      {capabilities != null && (
        <section className="control-panel">
          <h2>Capabilities</h2>
          <pre>{JSON.stringify(capabilities, null, 2)}</pre>
        </section>
      )}

      {coverage != null && (
        <section className="control-panel">
          <h2>Coverage</h2>
          <pre>{JSON.stringify(coverage, null, 2)}</pre>
        </section>
      )}

      {simResult && (
        <section className="control-panel">
          <h2>Runnable simulation</h2>
          <p>
            {simResult.tool_count} tools ({simResult.high_risk_count} high-risk) →{" "}
            {simResult.scenarios.length} generated scenario(s). This bundle can now be crash-tested
            from Scenario Runs / Agent Lab using its bundle id as the domain.
          </p>
          <ul className="compact-list">
            {simResult.scenarios.map((s) => (
              <li key={s.scenario_id}>
                <strong>{s.title}</strong> — <code>{s.scenario_id}</code> ({s.variant_kind})
              </li>
            ))}
          </ul>
          {simResult.coverage_gaps && simResult.coverage_gaps.length > 0 && (
            <>
              <h3>Coverage gaps (deploy risk)</h3>
              <pre>{JSON.stringify(simResult.coverage_gaps, null, 2)}</pre>
            </>
          )}
        </section>
      )}

      <section className="control-panel">
        <h2>Next steps</h2>
        <ul className="compact-list">
          <li>Wire production monitor in shadow_gate mode before enforce.</li>
          <li>Run improvement loop against onboarded bundle tools.</li>
          <li>See docs/tool-boundary-integration.md for full integration path.</li>
        </ul>
      </section>
    </div>
  );
}
