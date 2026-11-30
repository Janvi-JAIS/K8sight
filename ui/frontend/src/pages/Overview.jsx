import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import StatusBadge from "../components/StatusBadge";
import DataSourceTag from "../components/DataSourceTag";
import ArchitectureFlow from "../components/ArchitectureFlow";
import "../styles/page.css";

export default function Overview() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.overview().then(setData).catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>Overview</h1>
        <Card title="Backend not reachable">
          <p>{error}</p>
          <p className="muted">
            Check that the FastAPI backend is running and VITE_API_URL points at it.
          </p>
        </Card>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="page">
        <h1>Overview</h1>
        <p className="muted">Loading...</p>
      </div>
    );
  }

  return (
    <div className="page">
      <h1>Overview</h1>
      <p className="page-subtitle">
        Current state of the K8sight system, read from the live pipeline artifacts.
      </p>

      <div className="grid grid-3">
        <Card title="Kubernetes">
          <div className="stat-row">
            <span>{data.kubernetes.node}</span>
            <StatusBadge status={data.kubernetes.status} />
          </div>
          <DataSourceTag kind={data.kubernetes?.source || "static"} />
        </Card>

        <Card title="Application">
          <div className="stat-row">
            <span>{data.application.name}</span>
            <StatusBadge status={data.application.status} />
          </div>
          <DataSourceTag kind={data.application?.source || "static"} />
        </Card>

        <Card title="Monitoring">
          <div className="stat-row">
            <span>Prometheus</span>
            <StatusBadge status={data.monitoring.status} />
          </div>
          <DataSourceTag kind={data.monitoring?.source || "historical"} />
        </Card>

        <Card title="Workload Patterns">
          <div className="big-number">{data.workload_pattern_count}</div>
          <DataSourceTag kind="static" />
        </Card>

        <Card title="Dataset">
          <div className="big-number">
            {data.dataset_available ? data.dataset_total_observations : "—"}
          </div>
          <span className="muted">observations</span>
          <DataSourceTag kind="file" />
        </Card>

        <Card title="Implemented Intelligence">
          <ul className="check-list">
            <li>
              Classification{" "}
              <StatusBadge
                status={data.intelligence_implemented.classification ? "Implemented" : "Pending"}
                small
              />
            </li>
            <li>
              Forecasting{" "}
              <StatusBadge
                status={data.intelligence_implemented.forecasting ? "Implemented" : "Pending"}
                small
              />
            </li>
            <li>
              Right-Sizing{" "}
              <StatusBadge
                status={data.intelligence_implemented.right_sizing ? "Implemented" : "Pending"}
                small
              />
            </li>
          </ul>
          <DataSourceTag kind="file" />
        </Card>
      </div>

      <Card title="System Architecture" className="arch-card">
        <ArchitectureFlow stages={data.architecture_stages} />
      </Card>
    </div>
  );
}
