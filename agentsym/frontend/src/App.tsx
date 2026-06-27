import { useState } from "react";
import FakeAgentDemo from "./components/FakeAgentDemo";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "scenario-runs" | "playground";

function App() {
  const [activeTab, setActiveTab] = useState<TabId>("scenario-runs");

  return (
    <main className="app">
      <nav className="tab-shell" aria-label="AgentSym demo tabs">
        <button
          type="button"
          className={activeTab === "scenario-runs" ? "tab active" : "tab"}
          onClick={() => setActiveTab("scenario-runs")}
        >
          Scenario Runs
        </button>
        <button
          type="button"
          className={activeTab === "playground" ? "tab active" : "tab"}
          onClick={() => setActiveTab("playground")}
        >
          Playground
        </button>
      </nav>

      {activeTab === "scenario-runs" ? <ScenarioRunner /> : <FakeAgentDemo />}
    </main>
  );
}

export default App;
