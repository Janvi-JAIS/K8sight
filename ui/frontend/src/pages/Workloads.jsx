import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import StatusBadge from "../components/StatusBadge";
import "../styles/page.css";

export default function Workloads() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.workloads()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>Workloads</h1>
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
        <h1>Workloads</h1>
        <p className="muted">Loading workload patterns...</p>
      </div>
    );
  }

  return (
    <div className="page">
      <h1>Workloads</h1>
      <p className="page-subtitle">
        Synthetic workload patterns used to generate the K8sight training and
        evaluation data.
      </p>

      <div className="grid grid-3">
        {data.patterns.map((pattern) => (
          <Card title={pattern.name} key={pattern.id}>
            <div className="stat-row">
              <span>Observed samples</span>
              <strong>{pattern.observed_samples}</strong>
            </div>

            <p>{pattern.description}</p>

            <p className="muted">
              Duration: {pattern.duration_seconds} seconds
            </p>

            <p className="muted">
              Configuration: {pattern.config}
            </p>

            <div className="stat-row">
              <span>Controls</span>
              <StatusBadge
                status={
                  pattern.controls_enabled ? "Enabled" : "Disabled"
                }
              />
            </div>

            <p className="muted">
              {pattern.controls_note}
            </p>

            <DataSourceTag kind="static" />
          </Card>
        ))}
      </div>

      <Card title="Workload Summary">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Duration</strong></td>
              <td><strong>Configuration</strong></td>
              <td><strong>Samples</strong></td>
              <td><strong>Start/Stop</strong></td>
            </tr>
          </thead>
          <tbody>
            {data.patterns.map((pattern) => (
              <tr key={pattern.id}>
                <td><strong>{pattern.name}</strong></td>
                <td>{pattern.duration_seconds}s</td>
                <td>{pattern.config}</td>
                <td>{pattern.observed_samples}</td>
                <td>
                  <StatusBadge
                    status={
                      pattern.controls_enabled
                        ? "Enabled"
                        : "Disabled"
                    }
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <p className="muted">
          Start/Stop controls are intentionally disabled because this UI
          increment does not have a live workload-trigger endpoint.
        </p>
        <DataSourceTag kind="static" />
      </Card>
    </div>
  );
}
