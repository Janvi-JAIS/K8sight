import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import "../styles/page.css";

function num(value) {
  return Number(value).toFixed(2);
}

function signedPct(value) {
  if (value === null || value === undefined) {
    return <span className="muted" style={{ fontStyle: "italic" }}>Unavailable / Not provided</span>;
  }
  const n = Number(value);
  return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function pct(value) {
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatResource(val, unit, provided = true) {
  if (!provided || val === null || val === undefined) {
    return <span className="muted" style={{ fontStyle: "italic" }}>Unavailable / Not provided</span>;
  }
  return `${Number(val).toFixed(1)} ${unit}`;
}

export default function RightSizing() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [baselines, setBaselines] = useState(null);
  const [baselinesLoading, setBaselinesLoading] = useState(true);
  const [baselinesError, setBaselinesError] = useState(null);

  useEffect(() => {
    api.rightSizing()
      .then(setData)
      .catch((e) => setError(e.message));

    api.rightSizingBaselines()
      .then((res) => {
        setBaselines(res);
        setBaselinesLoading(false);
      })
      .catch((e) => {
        setBaselinesError(e.message);
        setBaselinesLoading(false);
      });
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>Right-Sizing</h1>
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
        <h1>Right-Sizing</h1>
        <p className="muted">Loading right-sizing results...</p>
      </div>
    );
  }

  const baseline = data.static_baseline;
  const recommendations = data.recommendations || {};
  const comparison = data.comparison || [];
  const comparisonItems = baselines?.comparisons || [];

  return (
    <div className="page">
      <h1>Right-Sizing</h1>
      <p className="page-subtitle">
        Static allocation compared with K8sight's forecast-guided recommendations and offline VPA/KRR baselines.
      </p>

      <div className="grid grid-3">
        <Card title="Static CPU Request">
          <div className="big-number">{baseline.cpu_request_mc}m</div>
          <span className="muted">currently deployed</span>
        </Card>

        <Card title="Static CPU Limit">
          <div className="big-number">{baseline.cpu_limit_mc}m</div>
          <span className="muted">currently deployed</span>
        </Card>

        <Card title="Static Memory">
          <div className="big-number">
            {baseline.mem_request_mib} / {baseline.mem_limit_mib} MiB
          </div>
          <span className="muted">request / limit</span>
        </Card>
      </div>

      {/* Phase 2: Historical Multi-Baseline Comparison Section */}
      <Card title="Historical Baseline Comparison (K8sight vs KRR vs VPA)">
        <div style={{ marginBottom: "16px", padding: "12px 14px", backgroundColor: "rgba(255, 255, 255, 0.04)", borderLeft: "3px solid var(--accent, #3b82f6)", borderRadius: "4px" }}>
          <p style={{ margin: "0 0 6px 0", fontWeight: "600" }}>
            Historical Recommendation Comparison -- Not a Real-Time Benchmark
          </p>
          <p className="muted" style={{ margin: 0, fontSize: "0.88rem", lineHeight: "1.45" }}>
            {baselines?.caveat || (
              "Historical recommendation comparison across distinct sizing approaches. Methods use different observation windows and objective functions (waste reduction vs target requests vs dynamic burst headroom); this comparison alone does not establish which method performs best in production."
            )}
          </p>
        </div>

        {baselinesLoading && (
          <p className="muted">Loading baseline comparison data...</p>
        )}

        {baselinesError && (
          <div style={{ color: "var(--danger, #ef4444)", padding: "10px 0" }}>
            Failed to load baseline comparison: {baselinesError}
          </div>
        )}

        {!baselinesLoading && !baselinesError && comparisonItems.length === 0 && (
          <p className="muted">No baseline comparison records found.</p>
        )}

        {!baselinesLoading && !baselinesError && comparisonItems.length > 0 && (
          <>
            <h3 style={{ margin: "16px 0 8px 0", fontSize: "1rem" }}>Recommended Allocations</h3>
            <table className="status-table" style={{ marginBottom: "20px" }}>
              <thead>
                <tr>
                  <td><strong>Method / Tool</strong></td>
                  <td><strong>Pattern</strong></td>
                  <td><strong>CPU Request</strong></td>
                  <td><strong>CPU Limit</strong></td>
                  <td><strong>Memory Request</strong></td>
                  <td><strong>Memory Limit</strong></td>
                </tr>
              </thead>
              <tbody>
                {comparisonItems.map((item, idx) => (
                  <tr key={`alloc-${idx}`}>
                    <td><strong>{item.tool}</strong></td>
                    <td>{item.workload_pattern}</td>
                    <td>{formatResource(item.cpu_request_mc, "m")}</td>
                    <td>{formatResource(item.cpu_limit_mc, "m", item.cpu_limit_provided)}</td>
                    <td>{formatResource(item.mem_request_mib, "MiB")}</td>
                    <td>{formatResource(item.mem_limit_mib, "MiB", item.mem_limit_provided)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3 style={{ margin: "16px 0 8px 0", fontSize: "1rem" }}>Resource Difference vs Static Baseline</h3>
            <table className="status-table" style={{ marginBottom: "20px" }}>
              <thead>
                <tr>
                  <td><strong>Method / Tool</strong></td>
                  <td><strong>Pattern</strong></td>
                  <td><strong>CPU Request vs Static</strong></td>
                  <td><strong>CPU Limit vs Static</strong></td>
                  <td><strong>Memory Request vs Static</strong></td>
                  <td><strong>Memory Limit vs Static</strong></td>
                </tr>
              </thead>
              <tbody>
                {comparisonItems.map((item, idx) => (
                  <tr key={`diff-${idx}`}>
                    <td><strong>{item.tool}</strong></td>
                    <td>{item.workload_pattern}</td>
                    <td>{signedPct(item.cpu_request_vs_static_pct)}</td>
                    <td>
                      {item.cpu_limit_provided
                        ? signedPct(item.cpu_limit_vs_static_pct)
                        : <span className="muted" style={{ fontStyle: "italic" }}>Unavailable / Not provided</span>}
                    </td>
                    <td>{signedPct(item.mem_request_vs_static_pct)}</td>
                    <td>
                      {item.mem_limit_provided
                        ? signedPct(item.mem_limit_vs_static_pct)
                        : <span className="muted" style={{ fontStyle: "italic" }}>Unavailable / Not provided</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3 style={{ margin: "16px 0 8px 0", fontSize: "1rem" }}>Method Observations & Operational Context</h3>
            <table className="status-table">
              <thead>
                <tr>
                  <td style={{ width: "18%" }}><strong>Method / Tool</strong></td>
                  <td style={{ width: "16%" }}><strong>Pattern</strong></td>
                  <td><strong>Observation / Context</strong></td>
                </tr>
              </thead>
              <tbody>
                {comparisonItems.map((item, idx) => (
                  <tr key={`obs-${idx}`}>
                    <td><strong>{item.tool}</strong></td>
                    <td>{item.workload_pattern}</td>
                    <td style={{ fontSize: "0.88rem", lineHeight: "1.4" }}>
                      {item.safety_observation || "Historical recommendation record."}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}

        <div style={{ marginTop: "16px" }}>
          <DataSourceTag kind="file" />
        </div>
      </Card>

      <Card title="Resource Recommendations by Workload Pattern">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>CPU Request</strong></td>
              <td><strong>CPU Limit</strong></td>
              <td><strong>Memory Request</strong></td>
              <td><strong>Memory Limit</strong></td>
            </tr>
          </thead>
          <tbody>
            {Object.entries(recommendations).map(([pattern, result]) => (
              <tr key={pattern}>
                <td><strong>{pattern}</strong></td>
                <td>{result.cpu_request_mc}m</td>
                <td>{result.cpu_limit_mc}m</td>
                <td>{result.mem_request_mib} MiB</td>
                <td>{result.mem_limit_mib} MiB</td>
              </tr>
            ))}
          </tbody>
        </table>

        <DataSourceTag kind="file" />
      </Card>

      <Card title="CPU Forecast Used by Right-Sizing">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Historical P90</strong></td>
              <td><strong>Forecast Mean</strong></td>
              <td><strong>Forecast Max</strong></td>
              <td><strong>Request Driver</strong></td>
              <td><strong>Limit Driver</strong></td>
            </tr>
          </thead>
          <tbody>
            {Object.entries(recommendations).map(([pattern, result]) => (
              <tr key={pattern}>
                <td>{pattern}</td>
                <td>{num(result.cpu_historical_percentiles_mc.p90)}m</td>
                <td>{num(result.cpu_forecast_mc.mean_next_60s)}m</td>
                <td>{num(result.cpu_forecast_mc.max_next_60s)}m</td>
                <td>{result.cpu_request_driver.replaceAll("_", " ")}</td>
                <td>{result.cpu_limit_driver.replaceAll("_", " ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Static vs Recommended Comparison">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>CPU Request Change</strong></td>
              <td><strong>CPU Limit Change</strong></td>
              <td><strong>Memory Request Change</strong></td>
              <td><strong>Memory Limit Change</strong></td>
            </tr>
          </thead>
          <tbody>
            {comparison.map((item) => (
              <tr key={item.pattern}>
                <td><strong>{item.pattern}</strong></td>
                <td>{signedPct(item.cpu_request_change_pct)}</td>
                <td>{signedPct(item.cpu_limit_change_pct)}</td>
                <td>{signedPct(item.mem_request_change_pct)}</td>
                <td>{signedPct(item.mem_limit_change_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Observed Risk on Static Configuration">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Limit-Exceedance Proxy (CPU)</strong></td>
              <td><strong>Limit-Exceedance Proxy (RAM)</strong></td>
              <td><strong>Low-Utilization Waste</strong></td>
              <td><strong>Evaluation</strong></td>
            </tr>
          </thead>
          <tbody>
            {comparison.map((item) => (
              <tr key={item.pattern}>
                <td>{item.pattern}</td>
                <td>
                  {pct(item.throttle_risk_fraction_of_samples_over_static_limit)}
                </td>
                <td>
                  {pct(item.oom_risk_fraction_of_samples_over_static_mem_limit)}
                </td>
                <td>
                  {pct(item.waste_fraction_of_samples_under_20pct_of_static_request)}
                </td>
                <td>{item.verdict.replaceAll("_", " ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Right-Sizing Method">
        <p className="muted">
          CPU recommendations use historical percentiles and the next-60-second
          forecast with the configured safety margins. Memory recommendations
          are based on historical percentiles only.
        </p>
        <p className="muted">
          Request margin: {Number(data.margins.request_margin) * 100}% |
          Limit margin: {Number(data.margins.limit_margin) * 100}% |
          CPU rounding: {data.margins.cpu_round_to_mc}m |
          Memory rounding: {data.margins.mem_round_to_mib} MiB
        </p>
        <DataSourceTag kind="file" />
      </Card>

      <Card title="Limitations">
        {data.limitations.map((item, index) => (
          <p className="muted" key={index}>
            {item}
          </p>
        ))}
      </Card>
    </div>
  );
}
