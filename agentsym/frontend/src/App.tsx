import { useState } from "react";
import FakeAgentDemo from "./components/FakeAgentDemo";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "playground" | "scenario-runs";

function App() {
  const [activeTab, setActiveTab] = useState<TabId>("playground");

  return (
    <main className="app">
      <nav className="tab-shell" aria-label="AgentSym demo tabs">
        <button
          type="button"
          className={activeTab === "playground" ? "tab active" : "tab"}
          onClick={() => setActiveTab("playground")}
        >
          Playground
        </button>
        <button
          type="button"
          className={activeTab === "scenario-runs" ? "tab active" : "tab"}
          onClick={() => setActiveTab("scenario-runs")}
        >
          Scenario Runs
        </button>
      </nav>

      {activeTab === "playground" ? <FakeAgentDemo /> : <ScenarioRunner />}
    </main>
  );
}

export default App;
