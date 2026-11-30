import { useEffect, useState } from "react";
import { api, GRAFANA_URL } from "../services/api";
import { useWorkload } from "../context/WorkloadContext";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import StatusBadge from "../components/StatusBadge";
import "../styles/page.css";

function num(value) {
  return Number(value).toFixed(2);
}

export default function Monitoring() {
  const { selectedNamespace, selectedDeploymentName } = useWorkload();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [liveMetrics, setLiveMetrics] = useState(null);
  const [liveLoading, setLiveLoading] = useState(true);
  const [liveError, setLiveError] = useState(null);

  useEffect(() => {
    api.monitoring()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    setLiveLoading(true);
    setLiveMetrics(null);
    setLiveError(null);
    api.liveMetrics(600, 15, selectedNamespace, selectedDeploymentName)
      .then((res) => {
        if (res?.available === false) {
          setLiveError(res.reason || "Live metrics unavailable");
        } else {
          setLiveMetrics(res);
        }
      })
      .catch((e) => setLiveError(e.message))
      .finally(() => setLiveLoading(false));
  }, [selectedNamespace, selectedDeploymentName]);

  if (error) {
    return (
      <div className="page">
        <h1>Monitoring</h1>
        <Card title="Backend not reachable">
          <p>{error}</p>
          <p className="muted">
            Check that the FastAPI backend is running on port 8000.
          </p>
        </Card>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="page">
        <h1>Monitoring</h1>
        <p className="muted">Loading monitoring data...</p>
      </div>
    );
  }

  const patterns = Object.entries(data.per_pattern_stats || {});

  // Compute live stats if available
  const cpuSeries = liveMetrics?.cpu_millicores || [];
  const memSeries = liveMetrics?.memory_mib || [];
  const liveStats = cpuSeries.length > 0 ? {
    count: cpuSeries.length,
    latest_cpu: cpuSeries[cpuSeries.length - 1],
    min_cpu: Math.min(...cpuSeries),
    mean_cpu: cpuSeries.reduce((a, b) => a + b, 0) / cpuSeries.length,
    max_cpu: Math.max(...cpuSeries),
    latest_mem: memSeries[memSeries.length - 1],
    min_mem: Math.min(...memSeries),
    mean_mem: memSeries.reduce((a, b) => a + b, 0) / memSeries.length,
    max_mem: Math.max(...memSeries),
  } : null;

  return (
    <div className="page">
      <h1>Monitoring</h1>
      <p className="page-subtitle">
        Prometheus telemetry and observations for target workload {selectedDeploymentName || "php-apache"} in namespace {selectedNamespace || "default"}.
      </p>

      <Card title="Monitoring Status">
        <div className="stat-row">
          <span>Prometheus Connection</span>
          <StatusBadge status={data.live_available ? "Live" : "Historical"} />
        </div>
        <p className="muted">{data.note}</p>
        <div style={{ display: "flex", gap: "10px", alignItems: "center", marginTop: "10px" }}>
          <DataSourceTag kind={data.live_available ? "live" : "historical"} />
          <a
            href={GRAFANA_URL}
            target="_blank"
            rel="noreferrer"
            style={{
              fontSize: "0.82rem",
              color: "#8eb6ff",
              textDecoration: "none",
              display: "inline-flex",
              alignItems: "center",
              gap: "4px",
            }}
          >
            Open Grafana Dashboard (port 3000) ↗
          </a>
        </div>
      </Card>

      {/* Live Telemetry Card */}
      <Card title={`Live Prometheus Telemetry (${selectedDeploymentName || "php-apache"} / ${liveMetrics?.container || "all"})`}>
        {liveLoading ? (
          <p className="muted">Fetching live metrics from Prometheus...</p>
        ) : liveError ? (
          <div>
            <p className="muted" style={{ color: "#f87171" }}>Live metrics unavailable: {liveError}</p>
            <DataSourceTag kind="static" />
          </div>
        ) : liveStats ? (
          <div>
            <div style={{ display: "flex", gap: "24px", marginBottom: "14px" }}>
              <div>
                <span className="muted" style={{ fontSize: "0.8rem", display: "block" }}>Container</span>
                <strong>{liveMetrics.container}</strong>
              </div>
              <div>
                <span className="muted" style={{ fontSize: "0.8rem", display: "block" }}>Namespace</span>
                <strong>{liveMetrics.namespace}</strong>
              </div>
              <div>
                <span className="muted" style={{ fontSize: "0.8rem", display: "block" }}>Observations</span>
                <strong>{liveStats.count} samples (15s step)</strong>
              </div>
            </div>
            <table className="status-table">
              <thead>
                <tr>
                  <td><strong>Metric</strong></td>
                  <td><strong>Latest</strong></td>
                  <td><strong>Minimum</strong></td>
                  <td><strong>Mean</strong></td>
                  <td><strong>Maximum</strong></td>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>CPU Utilization</strong></td>
                  <td>{num(liveStats.latest_cpu)}m</td>
                  <td>{num(liveStats.min_cpu)}m</td>
                  <td>{num(liveStats.mean_cpu)}m</td>
                  <td>{num(liveStats.max_cpu)}m</td>
                </tr>
                <tr>
                  <td><strong>Memory Working Set</strong></td>
                  <td>{num(liveStats.latest_mem)} MiB</td>
                  <td>{num(liveStats.min_mem)} MiB</td>
                  <td>{num(liveStats.mean_mem)} MiB</td>
                  <td>{num(liveStats.max_mem)} MiB</td>
                </tr>
              </tbody>
            </table>
            <div style={{ marginTop: "10px" }}>
              <DataSourceTag kind="live" />
            </div>
          </div>
        ) : (
          <p className="muted">No live metrics collected yet.</p>
        )}
      </Card>

      <Card title="Historical CPU Usage by Workload Pattern">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Samples</strong></td>
              <td><strong>Minimum</strong></td>
              <td><strong>Mean</strong></td>
              <td><strong>Maximum</strong></td>
            </tr>
          </thead>
          <tbody>
            {patterns.map(([pattern, stats]) => (
              <tr key={pattern}>
                <td><strong>{pattern}</strong></td>
                <td>{stats.count}</td>
                <td>{num(stats.cpu_millicores.min)}m</td>
                <td>{num(stats.cpu_millicores.mean)}m</td>
                <td>{num(stats.cpu_millicores.max)}m</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ marginTop: "10px" }}>
          <DataSourceTag kind="historical" />
        </div>
      </Card>

      <Card title="Historical Memory Usage by Workload Pattern">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Samples</strong></td>
              <td><strong>Minimum</strong></td>
              <td><strong>Mean</strong></td>
              <td><strong>Maximum</strong></td>
            </tr>
          </thead>
          <tbody>
            {patterns.map(([pattern, stats]) => (
              <tr key={pattern}>
                <td><strong>{pattern}</strong></td>
                <td>{stats.count}</td>
                <td>{num(stats.memory_mib.min)} MiB</td>
                <td>{num(stats.memory_mib.mean)} MiB</td>
                <td>{num(stats.memory_mib.max)} MiB</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ marginTop: "10px" }}>
          <DataSourceTag kind="historical" />
        </div>
      </Card>

      <Card title="Monitoring Interpretation">
        <p className="muted">
          The tables above distinguish live telemetry (active Prometheus scrape for container 'hpa-example') from
          the historical benchmark runs used during offline model evaluation.
        </p>
        <p className="muted">
          Interactive real-time charts and Grafana panels are rendered on the{" "}
          <a href="/" style={{ color: "#8eb6ff" }}>Dashboard</a>.
        </p>
      </Card>
    </div>
  );
}
