export type TabId =
  | "judge-demo"
  | "agent-lab"
  | "control-room"
  | "scenario-runs"
  | "playground"
  | "policy-workbench"
  | "onboard";

const VALID_TABS: TabId[] = [
  "judge-demo",
  "agent-lab",
  "control-room",
  "scenario-runs",
  "playground",
  "policy-workbench",
  "onboard",
];

export type RouteState = {
  tab: TabId;
  jobId?: string;
  runId?: string;
};

export function parseHashRoute(): RouteState {
  const raw = window.location.hash.replace(/^#/, "");
  if (!raw) return { tab: "judge-demo" };
  const [path, queryString] = raw.split("?");
  const normalizedPath = path.replace(/^\//, "");
  const tabCandidate = (normalizedPath === "lab" ? "judge-demo" : normalizedPath) as TabId;
  const tab = VALID_TABS.includes(tabCandidate) ? tabCandidate : "judge-demo";
  const params = new URLSearchParams(queryString ?? "");
  return {
    tab,
    jobId: params.get("job") ?? undefined,
    runId: params.get("run") ?? undefined,
  };
}

export function buildHashRoute(tab: TabId, params?: { job?: string; run?: string }): string {
  const qs = new URLSearchParams();
  if (params?.job) qs.set("job", params.job);
  if (params?.run) qs.set("run", params.run);
  const query = qs.toString();
  return `#/${tab}${query ? `?${query}` : ""}`;
}

export function navigateHash(tab: TabId, params?: { job?: string; run?: string }) {
  window.location.hash = buildHashRoute(tab, params);
}

export const LAST_JOB_STORAGE_KEY = "agentsym:lastJobId";
