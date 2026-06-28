import { useEffect, useState } from "react";
import AgentImprovementLab from "./components/AgentImprovementLab";
import ControlRoom from "./components/ControlRoom";
import FakeAgentDemo from "./components/FakeAgentDemo";
import JudgeDemo from "./components/JudgeDemo";
import MarketingLanding from "./components/MarketingLanding";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "deploy-gate" | "simulation-lab" | "control-room" | "scenario-runs" | "playground";

const routeToTab: Record<string, TabId> = {
  "/lab": "deploy-gate",
  "/deploy-gate": "deploy-gate",
  "/simulation-lab": "simulation-lab",
  "/scenario-runs": "scenario-runs",
  "/control-room": "control-room",
  "/playground": "playground",
};

const tabToRoute: Record<TabId, string> = {
  "deploy-gate": "/lab",
  "simulation-lab": "/simulation-lab",
  "scenario-runs": "/scenario-runs",
  "control-room": "/control-room",
  playground: "/playground",
};

const visibleTabs: Array<{ id: TabId; label: string }> = [
  { id: "deploy-gate", label: "Deploy Gate" },
  { id: "simulation-lab", label: "Simulation Lab" },
  { id: "control-room", label: "Production Monitor" },
];

const showDevTools = import.meta.env.VITE_SHOW_DEV_TOOLS === "true";

function currentPath() {
  return window.location.pathname === "/" ? "/" : window.location.pathname.replace(/\/$/, "");
}

function App() {
  const [path, setPath] = useState(currentPath);
  const activeTab = routeToTab[path] ?? "deploy-gate";

  useEffect(() => {
    const onPopState = () => setPath(currentPath());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  function navigate(nextPath: string) {
    window.history.pushState(null, "", nextPath);
    setPath(nextPath);
  }

  if (path === "/") {
    return <MarketingLanding onOpenLab={() => navigate("/lab")} />;
  }

  return (
    <main className="app">
      <header className="lab-topbar">
        <button type="button" className="lab-brand" onClick={() => navigate("/")}>
          AgentSym Lab
        </button>
        <nav className="tab-shell" aria-label="AgentSym lab navigation">
          <button type="button" className="tab" onClick={() => navigate("/")}>
            Home
          </button>
          {visibleTabs.map((tab) => (
            <button
              type="button"
              key={tab.id}
              className={activeTab === tab.id ? "tab active" : "tab"}
              onClick={() => navigate(tabToRoute[tab.id])}
            >
              {tab.label}
            </button>
          ))}
          {activeTab === "scenario-runs" && (
            <button type="button" className="tab active" onClick={() => navigate(tabToRoute["scenario-runs"])}>
              Evidence
            </button>
          )}
          {showDevTools && (
            <button
              type="button"
              className={activeTab === "playground" ? "tab active" : "tab"}
              onClick={() => navigate(tabToRoute.playground)}
            >
              Playground
            </button>
          )}
        </nav>
      </header>

      {activeTab === "deploy-gate" && (
        <JudgeDemo
          onOpenControlRoom={() => navigate(tabToRoute["control-room"])}
          onOpenPolicyWorkbench={() => navigate(tabToRoute["control-room"])}
          onOpenScenarioRuns={() => navigate(tabToRoute["scenario-runs"])}
        />
      )}
      {activeTab === "simulation-lab" && (
        <AgentImprovementLab onOpenScenarioRuns={() => navigate(tabToRoute["scenario-runs"])} />
      )}
      {activeTab === "control-room" && <ControlRoom />}
      {activeTab === "scenario-runs" && <ScenarioRunner />}
      {activeTab === "playground" && <FakeAgentDemo />}
    </main>
  );
}

export default App;
