import { useEffect, useState } from "react";
import AgentImprovementLab from "./components/AgentImprovementLab";
import ControlRoom from "./components/ControlRoom";
import FakeAgentDemo from "./components/FakeAgentDemo";
import MarketingLanding from "./components/MarketingLanding";
import ScenarioRunner from "./components/ScenarioRunner";
import "./App.css";

type TabId = "agent-lab" | "control-room" | "scenario-runs" | "playground";

const routeToTab: Record<string, TabId> = {
  "/lab": "agent-lab",
  "/scenario-runs": "scenario-runs",
  "/control-room": "control-room",
  "/playground": "playground",
};

const tabToRoute: Record<TabId, string> = {
  "agent-lab": "/lab",
  "scenario-runs": "/scenario-runs",
  "control-room": "/control-room",
  playground: "/playground",
};

const showDevTools = import.meta.env.VITE_SHOW_DEV_TOOLS === "true";

function currentPath() {
  return window.location.pathname === "/" ? "/" : window.location.pathname.replace(/\/$/, "");
}

function App() {
  const [path, setPath] = useState(currentPath);
  const activeTab = routeToTab[path] ?? "agent-lab";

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
      <nav className="tab-shell" aria-label="AgentSym demo tabs">
        <button type="button" className="tab" onClick={() => navigate("/")}>
          Home
        </button>
        <button
          type="button"
          className={activeTab === "agent-lab" ? "tab active" : "tab"}
          onClick={() => navigate(tabToRoute["agent-lab"])}
        >
          Agent Lab
        </button>
        <button
          type="button"
          className={activeTab === "control-room" ? "tab active" : "tab"}
          onClick={() => navigate(tabToRoute["control-room"])}
        >
          Control Room
        </button>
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

      {activeTab === "agent-lab" && (
        <AgentImprovementLab onOpenScenarioRuns={() => navigate(tabToRoute["scenario-runs"])} />
      )}
      {activeTab === "control-room" && <ControlRoom />}
      {activeTab === "scenario-runs" && <ScenarioRunner />}
      {activeTab === "playground" && <FakeAgentDemo />}
    </main>
  );
}

export default App;
