const BASE_URL = import.meta.env.VITE_API_URL?.trim() || "";

export const GRAFANA_URL = (import.meta.env.VITE_GRAFANA_URL || "http://localhost:3000").replace(/\/$/, "");
export const GRAFANA_DASHBOARD_URL =
  import.meta.env.VITE_GRAFANA_DASHBOARD_URL?.trim() ||
  "http://localhost:3000/d/k8sight-universal/k8sight-universal-workload-monitoring?orgId=1&from=now-15m&to=now&timezone=browser";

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
  rightSizingBaselines: (namespace = null, deployment = null, container = null) => {
    const params = new URLSearchParams();
    if (namespace) params.set("namespace", namespace);
    if (deployment) params.set("deployment", deployment);
    if (container) params.set("container", container);
    const qs = params.toString();
    return get(qs ? `/api/rightsizing/baselines?${qs}` : "/api/rightsizing/baselines");
  },
  system: () => get("/api/system"),
  health: () => get("/api/health"),
  clusterConnection: () => get("/api/cluster/connection"),
  clusterNamespaces: () => get("/api/cluster/namespaces"),
  clusterDiscovery: () => get("/api/cluster/discovery"),
  liveMetrics: (windowSeconds = 600, stepSeconds = 15, namespace = null, deployment = null, container = null) => {
    const params = new URLSearchParams({
      window_seconds: String(windowSeconds),
      step_seconds: String(stepSeconds),
    });
    if (namespace) params.set("namespace", namespace);
    if (deployment) params.set("deployment", deployment);
    if (container) params.set("container", container);
    return get(`/api/live/metrics?${params.toString()}`);
  },
  workloadTelemetry: (namespace, deployment, container = null, windowSeconds = 600, stepSeconds = 15) => {
    const params = new URLSearchParams({
      window_seconds: String(windowSeconds),
      step_seconds: String(stepSeconds),
    });
    if (namespace) params.set("namespace", namespace);
    if (deployment) params.set("deployment", deployment);
    if (container) params.set("container", container);
    return get(`/api/live/metrics?${params.toString()}`);
  },
  liveIntelligence: (namespace = null, deployment = null, container = null) => {
    const params = new URLSearchParams();
    if (namespace) params.set("namespace", namespace);
    if (deployment) params.set("deployment", deployment);
    if (container) params.set("container", container);
    const qs = params.toString();
    return get(qs ? `/api/live/intelligence?${qs}` : "/api/live/intelligence");
  },
};
