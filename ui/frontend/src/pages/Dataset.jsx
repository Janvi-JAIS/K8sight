import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import "../styles/page.css";

function num(value) {
  return Number(value).toFixed(2);
}

export default function Dataset() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.dataset()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>Dataset</h1>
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
        <h1>Dataset</h1>
        <p className="muted">Loading dataset...</p>
      </div>
    );
  }

  return (
    <div className="page">
      <h1>Dataset</h1>
      <p className="page-subtitle">
        Multi-run benchmark dataset and historical workload observations used by the K8sight ML pipeline.
      </p>

      <div className="grid grid-3">
        <Card title="Total Observations">
          <div className="big-number">{data.total_observations}</div>
          <span className="muted">rows in combined dataset</span>
        </Card>

        <Card title="Workload Patterns">
          <div className="big-number">
            {Object.keys(data.distribution).length}
          </div>
          <span className="muted">pattern classes</span>
        </Card>

        <Card title="Dataset Columns">
          <div className="big-number">{data.columns.length}</div>
          <span className="muted">available fields</span>
        </Card>
      </div>

      <Card title="Pattern Distribution">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Observations</strong></td>
              <td><strong>Share</strong></td>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.distribution).map(([pattern, count]) => (
              <tr key={pattern}>
                <td><strong>{pattern}</strong></td>
                <td>{count}</td>
                <td>
                  {((count / data.total_observations) * 100).toFixed(2)}%
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="CPU and Memory Statistics by Pattern">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Count</strong></td>
              <td><strong>CPU Min</strong></td>
              <td><strong>CPU Max</strong></td>
              <td><strong>CPU Mean</strong></td>
              <td><strong>Memory Min</strong></td>
              <td><strong>Memory Max</strong></td>
              <td><strong>Memory Mean</strong></td>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.per_pattern_stats).map(
              ([pattern, stats]) => (
                <tr key={pattern}>
                  <td><strong>{pattern}</strong></td>
                  <td>{stats.count}</td>
                  <td>{num(stats.cpu_millicores.min)}m</td>
                  <td>{num(stats.cpu_millicores.max)}m</td>
                  <td>{num(stats.cpu_millicores.mean)}m</td>
                  <td>{num(stats.memory_mib.min)} MiB</td>
                  <td>{num(stats.memory_mib.max)} MiB</td>
                  <td>{num(stats.memory_mib.mean)} MiB</td>
                </tr>
              )
            )}
          </tbody>
        </table>
      </Card>

      <Card title="Dataset Schema">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>#</strong></td>
              <td><strong>Column</strong></td>
            </tr>
          </thead>
          <tbody>
            {data.columns.map((column, index) => (
              <tr key={column}>
                <td>{index + 1}</td>
                <td>{column}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <DataSourceTag kind="file" />
      </Card>

      <Card title="Row Preview">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Timestamp</strong></td>
              <td><strong>Pod</strong></td>
              <td><strong>CPU (m)</strong></td>
              <td><strong>Memory (MiB)</strong></td>
              <td><strong>Pattern</strong></td>
            </tr>
          </thead>
          <tbody>
            {data.preview_rows.map((row, index) => (
              <tr key={`${row.timestamp}-${index}`}>
                <td>{row.timestamp}</td>
                <td>{row.pod}</td>
                <td>{num(row.cpu_millicores)}</td>
                <td>{num(row.memory_mib)}</td>
                <td>{row.pattern}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Data Quality Note">
        <p className="muted">{data.data_quality_note}</p>
        <DataSourceTag kind="file" />
      </Card>
    </div>
  );
}
