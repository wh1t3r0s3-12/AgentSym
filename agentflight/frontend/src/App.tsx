import { useEffect, useState } from "react";
import { fetchHealth } from "./api";
import "./App.css";

function App() {
  const [health, setHealth] = useState<string>("checking...");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchHealth()
      .then((data) => setHealth(`${data.status} (${data.service})`))
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <main className="app">
      <h1>AgentFlight</h1>
      <p className="tagline">CI/CD for tool-using business agents</p>
      <section className="status-card">
        <h2>Backend</h2>
        {error ? (
          <p className="error">{error}</p>
        ) : (
          <p className="ok">{health}</p>
        )}
        <p className="hint">Step B0 — repo shell is running.</p>
      </section>
    </main>
  );
}

export default App;
