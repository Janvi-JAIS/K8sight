

import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import StatusBadge from "../components/StatusBadge";
import "../styles/page.css";

export default function Cluster() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.cluster()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>Cluster</h1>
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
        <h1>Cluster</h1>
        <p className="muted">Loading cluster information...</p>
      </div>
    );
  }

  const workload = data.target_workload;
  const isLive = data.source === "live";

  return (
    <div className="page">
      <h1>Cluster</h1>
      <p className="page-subtitle">
        Kubernetes cluster status and target workload configuration.
      </p>

      <Card title="Data Source">
        <div className="stat-row">
          <span>Cluster information</span>
          <StatusBadge status={isLive ? "Live" : "Static"} />
        </div>
        <p className="muted">{data.note}</p>
        <DataSourceTag kind={isLive ? "live" : "static"} />
        {data.error && (
          <p className="muted">Connection detail: {data.error}</p>
        )}
      </Card>

      <div className="grid grid-3">
        <Card title="Kubernetes Node">
          <div className="big-number">{data.node.name}</div>
          <StatusBadge status={data.node.status.replaceAll("_", " ")} />
        </Card>

        <Card title="Target Workload">
          <div className="big-number">{workload.name}</div>
          <StatusBadge status={workload.pod_status || "Unknown"} />
          <p className="muted">
            Namespace: {workload.namespace || "default"}
          </p>
        </Card>

        <Card title="Known Components">
          <div className="big-number">{data.known_components.length}</div>
          <span className="muted">recorded components</span>
        </Card>
      </div>

      <Card title="Live Target Pod">
        <p>
          <strong>Pod name:</strong>{" "}
          {workload.pod_name || "No matching pod found"}
        </p>
        <p>
          <strong>Pod status:</strong> {workload.pod_status || "Unknown"}
        </p>
        <p>
          <strong>Namespace:</strong> {workload.namespace || "default"}
        </p>
        <DataSourceTag kind={isLive ? "live" : "static"} />
      </Card>

      <Card title="Target Workload Resource Configuration">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Resource</strong></td>
              <td><strong>Request</strong></td>
              <td><strong>Limit</strong></td>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>CPU</strong></td>
              <td>{workload.cpu_request_mc}m</td>
              <td>{workload.cpu_limit_mc}m</td>
            </tr>
            <tr>
              <td><strong>Memory</strong></td>
              <td>{workload.memory_request_mib} MiB</td>
              <td>{workload.memory_limit_mib} MiB</td>
            </tr>
          </tbody>
        </table>
        <DataSourceTag kind={isLive ? "live" : "static"} />
      </Card>

      <Card title="Known Kubernetes Components">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>#</strong></td>
              <td><strong>Component</strong></td>
            </tr>
          </thead>
          <tbody>
            {data.known_components.map((component, index) => (
              <tr key={component}>
                <td>{index + 1}</td>
                <td>{component}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Live Connection Status">
        <p>
          {isLive
            ? "Connected to the Kubernetes API. Node, pod status, and container resource settings are being read live."
            : "Live Kubernetes data is unavailable. The page is showing recorded configuration instead."}
        </p>
        <DataSourceTag kind={isLive ? "live" : "static"} />
      </Card>
    </div>
  );
}
