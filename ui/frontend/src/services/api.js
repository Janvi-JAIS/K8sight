const BASE_URL = import.meta.env.VITE_API_URL?.trim() || "";

export const GRAFANA_URL = (import.meta.env.VITE_GRAFANA_URL || "http://localhost:3000").replace(/\/$/, "");
export const GRAFANA_DASHBOARD_URL =
  import.meta.env.VITE_GRAFANA_DASHBOARD_URL?.trim() ||
  "http://localhost:3000/d/eg27bfdp9rrb4d/k8sight-monioring?orgId=1&from=now-6h&to=now&timezone=browser";

async function get(path) {
  const res = await fetch(`${BASE_URL}${path}`);
  if (!res.ok) {
    throw new Error(`Request to ${path} failed: ${res.status}`);
  }
  return res.json();
}

export const api = {
  overview: () => get("/api/overview"),
  cluster: () => get("/api/cluster"),
  workloads: () => get("/api/workloads"),
  monitoring: () => get("/api/monitoring"),
  monitoringSeries: (pattern) =>
    get(`/api/monitoring/series?pattern=${encodeURIComponent(pattern)}`),
  dataset: () => get("/api/dataset"),
  mlClassification: () => get("/api/ml/classification"),
  mlForecasting: () => get("/api/ml/forecasting"),
  rightSizing: () => get("/api/rightsizing"),
  rightSizingBaselines: () => get("/api/rightsizing/baselines"),
  system: () => get("/api/system"),
  health: () => get("/api/health"),
  liveMetrics: (windowSeconds = 600, stepSeconds = 15) =>
    get(`/api/live/metrics?window_seconds=${windowSeconds}&step_seconds=${stepSeconds}`),
  liveIntelligence: () => get("/api/live/intelligence"),
};
