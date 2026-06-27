import { useState } from "react";
import ControlRoom from "./components/ControlRoom";
import FakeAgentDemo from "./components/FakeAgentDemo";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "control-room" | "scenario-runs" | "playground";

function App() {
  const [activeTab, setActiveTab] = useState<TabId>("control-room");

  return (
    <main className="app">
      <nav className="tab-shell" aria-label="AgentSym demo tabs">
        <button
          type="button"
          className={activeTab === "control-room" ? "tab active" : "tab"}
          onClick={() => setActiveTab("control-room")}
        >
          Control Room
        </button>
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

      {activeTab === "control-room" && <ControlRoom />}
      {activeTab === "scenario-runs" && <ScenarioRunner />}
      {activeTab === "playground" && <FakeAgentDemo />}
    </main>
  );
}

export default App;
