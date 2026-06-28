import { useCallback, useEffect, useState } from "react";
import AgentImprovementLab from "./components/AgentImprovementLab";
import ControlRoom from "./components/ControlRoom";
import FakeAgentDemo from "./components/FakeAgentDemo";
import JudgeDemo from "./components/JudgeDemo";
import PolicyWorkbench from "./components/PolicyWorkbench";
import ScenarioRunner from "./components/ScenarioRunner";
import ToolBundleOnboard from "./components/ToolBundleOnboard";
import { buildHashRoute, parseHashRoute, type TabId } from "./navigation";
import "./App.css";

const TAB_IDS: TabId[] = [
  "judge-demo",
  "agent-lab",
  "scenario-runs",
  "control-room",
  "policy-workbench",
  "onboard",
  "playground",
];

const VISIBLE_LAB_TABS: Array<{ id: TabId; label: string }> = [
  { id: "judge-demo", label: "Deploy Gate" },
  { id: "agent-lab", label: "Simulation Lab" },
  { id: "control-room", label: "Production Monitor" },
  { id: "policy-workbench", label: "Policy Loop" },
];

function App() {
  const [activeTab, setActiveTab] = useState<TabId>("judge-demo");
  const [deepLink, setDeepLink] = useState<{ jobId?: string; runId?: string }>({});

  const syncFromHash = useCallback(() => {
    const parsed = parseHashRoute();
    if (TAB_IDS.includes(parsed.tab)) {
      setActiveTab(parsed.tab);
    }
    setDeepLink({ jobId: parsed.jobId, runId: parsed.runId });
  }, []);

  useEffect(() => {
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, [syncFromHash]);

  function openScenarioRuns(params?: { job?: string; run?: string }) {
    window.location.hash = buildHashRoute("scenario-runs", params);
    setActiveTab("scenario-runs");
    setDeepLink({ jobId: params?.job, runId: params?.run });
  }

  function openControlRoom() {
    window.location.hash = buildHashRoute("control-room");
    setActiveTab("control-room");
  }

  function openPolicyWorkbench() {
    window.location.hash = buildHashRoute("policy-workbench");
    setActiveTab("policy-workbench");
  }

  function selectTab(tab: TabId) {
    window.location.hash = buildHashRoute(tab);
    setActiveTab(tab);
  }

  return (
    <main className="app">
      <header className="lab-topbar">
        <button type="button" className="lab-brand" onClick={() => selectTab("judge-demo")}>
          AgentSym Lab
        </button>
        <nav className="tab-shell" aria-label="AgentSym lab navigation">
          {VISIBLE_LAB_TABS.map((tab) => (
            <button
              type="button"
              key={tab.id}
              className={activeTab === tab.id ? "tab active" : "tab"}
              onClick={() => selectTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </nav>
      </header>

      {activeTab === "judge-demo" && (
        <JudgeDemo
          onOpenControlRoom={openControlRoom}
          onOpenPolicyWorkbench={openPolicyWorkbench}
          onOpenScenarioRuns={openScenarioRuns}
        />
      )}
      {activeTab === "agent-lab" && (
        <AgentImprovementLab
          onNavigateToScenarioRuns={openScenarioRuns}
          onOpenControlRoom={openControlRoom}
        />
      )}
      {activeTab === "control-room" && <ControlRoom onOpenScenarioRuns={openScenarioRuns} />}
      {activeTab === "scenario-runs" && <ScenarioRunner deepLink={deepLink} />}
      {activeTab === "policy-workbench" && (
        <PolicyWorkbench buildId={`lab-${new Date().toISOString().slice(0, 10)}`} domainId="finance_ap" />
      )}
      {activeTab === "onboard" && <ToolBundleOnboard />}
      {activeTab === "playground" && <FakeAgentDemo />}
    </main>
  );
}

export default App;
