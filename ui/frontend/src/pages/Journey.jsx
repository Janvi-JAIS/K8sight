import { useEffect, useMemo, useState } from "react";
import { api, GRAFANA_DASHBOARD_URL, GRAFANA_URL } from "../services/api";
import "../styles/dashboard.css";

const DEFAULT_PATTERNS = [
  { id: "live", name: "🔴 Live (php-apache)", description: "Live Prometheus telemetry and end-to-end ML pipeline for container 'hpa-example' in namespace 'default'." },
  { id: "stable", name: "Stable", description: "Constant, low-variance load." },
  { id: "increasing", name: "Increasing", description: "Load ramps steadily from low to high." },
  { id: "periodic", name: "Periodic", description: "Load oscillates smoothly (sine wave)." },
  { id: "spike", name: "Spike", description: "Baseline load with a sudden short burst." },
  { id: "random_spike", name: "Random Spike", description: "Baseline load with unpredictable random bursts." },
];

const initialData = {
  dataset: null,
  series: null,
  classification: null,
  forecasting: null,
  rightSizing: null,
};

function numberText(value, digits = 1) {
  if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

function metricPercent(value) {
  if (value === null || value === undefined || value === "") return "—";
  return Number.isFinite(Number(value)) ? `${(Number(value) * 100).toFixed(1)}%` : "—";
}

function StateMessage({ loading, error, empty = "No observations available." }) {
  if (loading) return <div className="state-message">Loading workload data…</div>;
  if (error) return <div className="state-message state-error">{error}</div>;
  return <div className="state-message">{empty}</div>;
}

function splitPath(points) {
  const paths = [];
  let current = [];
  points.forEach((point) => {
    if (!point) {
      if (current.length) paths.push(current);
      current = [];
    } else {
      current.push(point);
    }
  });
  if (current.length) paths.push(current);
  return paths;
}

function SeriesChart({ rows, valueKey, unit, title, stepSeconds = 15, forecast = [] }) {
  const validRows = (rows || []).filter((row) => Number.isFinite(Number(row[valueKey])));
  const futureValues = (forecast || []).map(Number).filter(Number.isFinite);
  if (!validRows.length) return <div className="chart-empty">No observations available.</div>;

  const width = 820;
  const height = 250;
  const pad = { top: 22, right: 22, bottom: 38, left: 58 };

  // Support both numeric epoch seconds/ms and ISO date strings
  const dates = validRows.map((row) => {
    if (typeof row.timestamp === "number") {
      return row.timestamp > 1e11 ? row.timestamp : row.timestamp * 1000;
    }
    const parsed = Date.parse(row.timestamp);
    return Number.isFinite(parsed) ? parsed : null;
  });
  const validDates = dates.every((d) => d !== null && Number.isFinite(d));
  const firstTime = validDates ? dates[0] : 0;
  const xTimes = validRows.map((_, index) => validDates ? (dates[index] - firstTime) / 1000 : index * stepSeconds);
  const lastTime = xTimes.at(-1) || 0;
  const futureTimes = futureValues.map((_, index) => lastTime + (index + 1) * stepSeconds);
  const values = [...validRows.map((row) => Number(row[valueKey])), ...futureValues];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const maxTime = Math.max(xTimes.at(-1) || 0, futureTimes.at(-1) || 0, stepSeconds);
  const x = (seconds) => pad.left + (seconds / maxTime) * (width - pad.left - pad.right);
  const y = (value) => pad.top + ((max - value) / range) * (height - pad.top - pad.bottom);

  const historicalPoints = validRows.map((row, index) => {
    const gap = index > 0 && xTimes[index] - xTimes[index - 1] > stepSeconds * 1.5;
    return {
      x: x(xTimes[index]),
      y: y(Number(row[valueKey])),
      breakBefore: gap,
    };
  });
  const historicalSegments = [];
  let segment = [];
  historicalPoints.forEach((point) => {
    if (point.breakBefore && segment.length) {
      historicalSegments.push(segment);
      segment = [];
    }
    segment.push(point);
  });
  if (segment.length) historicalSegments.push(segment);
  const forecastPoints = futureValues.map((value, index) => ({ x: x(futureTimes[index]), y: y(value) }));
  const forecastSegment = futureValues.length
    ? [{ x: x(lastTime), y: y(Number(validRows.at(-1)[valueKey])) }, ...forecastPoints]
    : [];
  const pointPath = (segmentPoints) => segmentPoints
    .map((point, index) => `${index ? "L" : "M"}${point.x.toFixed(1)},${point.y.toFixed(1)}`)
    .join(" ");
  const chartEndX = width - pad.right;
  const lastHistoryX = x(lastTime);
  const firstLabel = validDates ? new Date(dates[0]).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "Start";
  const lastLabel = validDates ? new Date(dates.at(-1)).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : `${validRows.length} samples`;

  return (
    <div className="chart-panel">
      <div className="chart-heading">
        <strong>{title}</strong>
        <span className="chart-legend">
          <i className="legend-swatch history-swatch" /> History
          {futureValues.length > 0 && <><i className="legend-swatch forecast-swatch" /> 60s forecast</>}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="series-chart" role="img" aria-label={title}>
        <line x1={pad.left} x2={chartEndX} y1={height - pad.bottom} y2={height - pad.bottom} className="chart-grid" />
        <line x1={pad.left} x2={pad.left} y1={pad.top} y2={height - pad.bottom} className="chart-grid" />
        <line x1={pad.left} x2={chartEndX} y1={(height - pad.bottom + pad.top) / 2} y2={(height - pad.bottom + pad.top) / 2} className="chart-grid chart-grid-soft" />
        {historicalSegments.map((points, index) => (
          <path key={index} d={pointPath(points)} className="chart-history" fill="none" />
        ))}
        {futureValues.length > 0 && <>
          <line x1={lastHistoryX} x2={lastHistoryX} y1={pad.top} y2={height - pad.bottom} className="chart-divider" />
          <path d={pointPath(forecastSegment)} className="chart-forecast" fill="none" />
        </>}
        <text x="8" y={pad.top + 5} className="chart-label">{numberText(max, 0)} {unit}</text>
        <text x="8" y={height - pad.bottom} className="chart-label">{numberText(min, 0)} {unit}</text>
        <text x={pad.left} y={height - 9} className="chart-label">{firstLabel}</text>
        <text x={Math.max(pad.left + 72, lastHistoryX - 30)} y={height - 9} className="chart-label">{lastLabel}</text>
        {futureValues.length > 0 && <text x={chartEndX - 38} y={height - 9} className="chart-label">+60s</text>}
      </svg>
      <div className="chart-footnote">Timestamps plotted at observed intervals; sampling gaps remain visible.</div>
    </div>
  );
}

function SectionHeading({ eyebrow, title, detail, index }) {
  return (
    <div className="section-heading">
      <span className="section-index">{index}</span>
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h2>{title}</h2>
        <p>{detail}</p>
      </div>
    </div>
  );
}

function getEmbedUrl(rawUrl) {
  if (!rawUrl) return "";
  try {
    const url = new URL(rawUrl, window.location.origin);
    if (!url.searchParams.has("kiosk")) {
      url.searchParams.set("kiosk", "1");
    }
    return url.toString();
  } catch {
    if (rawUrl.includes("kiosk")) return rawUrl;
    return `${rawUrl}${rawUrl.includes("?") ? "&" : "?"}kiosk=1`;
  }
}

function GrafanaPanel() {
  const [frameState, setFrameState] = useState("loading");
  const [retry, setRetry] = useState(0);
  const configured = Boolean(GRAFANA_DASHBOARD_URL || GRAFANA_URL);
  const source = GRAFANA_DASHBOARD_URL || GRAFANA_URL;
  const embedUrl = useMemo(() => getEmbedUrl(source), [source]);

  useEffect(() => {
    if (!configured) return undefined;
    setFrameState("loading");
    const timer = window.setTimeout(
      () => setFrameState((state) => (state === "loading" ? "blocked" : state)),
      9000
    );
    return () => window.clearTimeout(timer);
  }, [configured, embedUrl, retry]);

  return (
    <section className="monitoring-section" aria-labelledby="monitoring-title">
      <SectionHeading
        index="01"
        eyebrow="Live monitoring"
        title="Grafana"
        detail="Cluster telemetry and workload signals"
      />
      <div className="grafana-card">
        {!configured ? (
          <div className="grafana-message">
            <strong>Grafana is not configured.</strong>
            <span>
              Set VITE_GRAFANA_URL or VITE_GRAFANA_DASHBOARD_URL in the frontend environment.
            </span>
          </div>
        ) : (
          <>
            <div className="grafana-toolbar">
              <span className={`grafana-indicator ${frameState}`} />
              <span>
                {frameState === "loaded"
                  ? "Grafana dashboard connected"
                  : frameState === "blocked"
                  ? "Grafana connection unavailable"
                  : "Connecting to Grafana (port 3000)..."}
              </span>
              <a href={source} target="_blank" rel="noreferrer">
                Open in Grafana ↗
              </a>
            </div>
            <div className="grafana-frame-wrap">
              <iframe
                key={`${embedUrl}-${retry}`}
                title="Grafana monitoring"
                src={embedUrl}
                loading="lazy"
                onLoad={() => setFrameState("loaded")}
                onError={() => setFrameState("blocked")}
                referrerPolicy="no-referrer"
              />
              {frameState === "blocked" && (
                <div className="grafana-overlay">
                  <strong>Grafana dashboard could not be loaded.</strong>
                  <span>
                    Ensure Grafana is running on port 3000 (e.g. <code>kubectl port-forward svc/grafana 3000:3000</code>) and that iframe embedding is enabled.
                  </span>
                  <div style={{ display: "flex", gap: "10px", marginTop: "6px" }}>
                    <button type="button" onClick={() => setRetry((count) => count + 1)}>
                      Retry connection
                    </button>
                    <a
                      href={source}
                      target="_blank"
                      rel="noreferrer"
                      style={{
                        border: "1px solid #3b5e91",
                        borderRadius: "6px",
                        background: "#17243a",
                        color: "#bdd1f7",
                        padding: "8px 13px",
                        textDecoration: "none",
                        fontSize: "0.84rem",
                        display: "inline-block",
                      }}
                    >
                      Open in new tab ↗
                    </a>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

export default function Journey() {
  const [selected, setSelected] = useState("live");
  const [workloads, setWorkloads] = useState([]);
  const [data, setData] = useState(initialData);
  const [liveData, setLiveData] = useState(null);
  const [liveError, setLiveError] = useState(null);
  const [workloadError, setWorkloadError] = useState(null);
  const [sectionErrors, setSectionErrors] = useState({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let current = true;
    api.workloads()
      .then((result) => {
        if (!current) return;
        const list = Array.isArray(result)
          ? result
          : Array.isArray(result?.patterns)
          ? result.patterns
          : [];
        setWorkloads(list);
      })
      .catch((error) => {
        if (current) setWorkloadError(error.message);
      });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setSectionErrors({});

    if (selected === "live") {
      api.liveIntelligence()
        .then((res) => {
          if (!current) return;
          if (res?.available === false) {
            setLiveError(res.reason || "Live pipeline unavailable");
            setLiveData(null);
          } else {
            setLiveData(res);
            setLiveError(null);
          }
        })
        .catch((err) => {
          if (!current) return;
          setLiveError(err.message);
          setLiveData(null);
        })
        .finally(() => {
          if (current) setLoading(false);
        });
    } else {
      setData(initialData);
      const requests = {
        dataset: api.dataset,
        series: () => api.monitoringSeries(selected),
        classification: api.mlClassification,
        forecasting: api.mlForecasting,
        rightSizing: api.rightSizing,
      };

      Object.entries(requests).forEach(([key, request]) => {
        request()
          .then((response) => {
            if (!current) return;
            if (response?.available === false) {
              setSectionErrors((previous) => ({ ...previous, [key]: response.reason || "Artifact unavailable." }));
            } else {
              setData((previous) => ({ ...previous, [key]: response }));
            }
          })
          .catch((error) => {
            if (!current) return;
            setSectionErrors((previous) => ({ ...previous, [key]: error.message }));
          })
          .finally(() => {
            if (current) setLoading(false);
          });
      });
    }

    return () => { current = false; };
  }, [selected]);

  const workload = useMemo(() => {
    return DEFAULT_PATTERNS.find((item) => item.id === selected) || { id: selected, name: selected };
  }, [selected]);

  const isLive = selected === "live";

  // Compute live stats and series if in live mode
  const liveSeries = useMemo(() => {
    if (!isLive || !liveData?.telemetry_series) return [];
    return liveData.telemetry_series;
  }, [isLive, liveData]);

  const liveStats = useMemo(() => {
    if (!liveSeries.length) return null;
    const cpuVals = liveSeries.map((r) => r.cpu_millicores);
    const memVals = liveSeries.map((r) => r.memory_mib);
    return {
      cpu_millicores: {
        min: Math.min(...cpuVals),
        mean: cpuVals.reduce((a, b) => a + b, 0) / cpuVals.length,
        max: Math.max(...cpuVals),
      },
      memory_mib: {
        min: Math.min(...memVals),
        mean: memVals.reduce((a, b) => a + b, 0) / memVals.length,
        max: Math.max(...memVals),
      },
    };
  }, [liveSeries]);

  const stats = isLive ? liveStats : data.dataset?.per_pattern_stats?.[selected];
  const rows = isLive ? liveSeries : (Array.isArray(data.series?.rows) ? data.series.rows : []);
  const classifierMetrics = isLive ? liveData?.classification : data.classification?.metrics;
  const classifierName = isLive
    ? (liveData?.classification?.model || "Multi-Run Logistic Regression (v1)")
    : (classifierMetrics?.selection?.selected?.replaceAll("_", " ") || classifierMetrics?.selected_model?.name || "Logistic Regression");
  const perClass = classifierMetrics?.selected_model_per_class || classifierMetrics?.selected_model_test_metrics || {};
  const classReport = isLive ? null : perClass[selected];
  const limitation = isLive
    ? "Evaluated over sliding windows of size 8 (120s) with stride 1 on live Prometheus telemetry."
    : (data.classification?.limitation || classifierMetrics?.limitation);
  const forecastMetrics = isLive
    ? {
        selected: liveData?.cpu_forecast?.model || "Multi-Run Forecaster",
        mae: 0.0,
        rmse: 0.0,
        horizon: "60s (4 steps)",
      }
    : data.forecasting?.metrics;
  const recommendation = isLive
    ? liveData?.recommendation?.recommended
    : data.rightSizing?.recommendations?.[selected];
  const comparison = useMemo(() => {
    if (isLive && liveData) {
      return {
        static_cpu_request_mc: liveData.static_baseline?.cpu_request_mc,
        static_cpu_limit_mc: liveData.static_baseline?.cpu_limit_mc,
        static_mem_request_mib: liveData.static_baseline?.mem_request_mib,
        static_mem_limit_mib: liveData.static_baseline?.mem_limit_mib,
        action: liveData.recommendation?.action,
        action_reason: liveData.recommendation?.action_reason,
        safety_warnings: liveData.recommendation?.safety_warnings || [],
      };
    }
    const list = Array.isArray(data.rightSizing?.comparison) ? data.rightSizing.comparison : [];
    return list.find((item) => item.pattern === selected) || null;
  }, [isLive, liveData, data.rightSizing, selected]);

  const forecastValues = isLive
    ? (liveData?.cpu_forecast?.values || [])
    : (Array.isArray(recommendation?.cpu_forecast_values_mc)
        ? recommendation.cpu_forecast_values_mc
        : (recommendation?.cpu_forecast_mc?.values || []));

  return (
    <div className="dashboard-page">
      <header className="dashboard-intro">
        <div>
          <div className="eyebrow">Kubernetes workload intelligence</div>
          <h1>Understand workload behavior. Plan what comes next.</h1>
          <p>Live cluster telemetry, model classification, 60s CPU forecast, and resource right-sizing.</p>
        </div>
        <div className="target-chip">
          <span>Target workload</span>
          <strong>{workloadError ? "Unavailable" : "php-apache"}</strong>
          <small>{isLive ? "Live container telemetry" : "Recorded workload target"}</small>
        </div>
      </header>

      <GrafanaPanel />

      <section className="intelligence-section" aria-labelledby="intelligence-title">
        <SectionHeading index="02" eyebrow="Workload Intelligence" title="Live Telemetry & Guidance" detail="Synthesizes live Prometheus metrics, classifier validation, forecast horizon, and right-sizing guidance." />

        <div className="workload-control panel">
          <div>
            <span className="eyebrow">{isLive ? "Telemetry Source" : "Workload pattern"}</span>
            <strong className="selected-pattern">{workload?.name || selected}</strong>
            <span className="workload-description">{workload?.description || "Select a workload profile below to inspect metrics and guidance."}</span>
          </div>
          <div className="pattern-picker" role="radiogroup" aria-label="Select workload pattern">
            {DEFAULT_PATTERNS.map((pattern) => (
              <button
                key={pattern.id}
                type="button"
                className={`pattern-button${selected === pattern.id ? " selected" : ""}`}
                onClick={() => setSelected(pattern.id)}
                aria-pressed={selected === pattern.id}
                style={pattern.id === "live" ? { borderColor: "#4ade80", fontWeight: "600" } : {}}
              >
                {pattern.name}
              </button>
            ))}
          </div>
          {workloadError && <div className="inline-error">Could not reach cluster configuration: {workloadError}</div>}
          {isLive && liveError && <div className="inline-error">Live pipeline warning: {liveError}</div>}
        </div>

        <div className="analysis-grid">
          {/* PANEL 1: OBSERVED METRICS */}
          <article className="panel observation-panel">
            <div className="panel-header">
              <div>
                <div className="eyebrow">{isLive ? "Live Telemetry" : "Observed metrics"}</div>
                <h3>{isLive ? "Prometheus Metrics" : "Historical telemetry"}</h3>
              </div>
              <span className="data-label">{isLive ? "Live (hpa-example)" : "Collected run"}</span>
            </div>
            {isLive ? (
              liveError ? (
                <StateMessage error={liveError} />
              ) : loading && !rows.length ? (
                <StateMessage loading />
              ) : rows.length && stats ? (
                <>
                  <div className="summary-metrics">
                    <div><span>CPU mean</span><strong>{numberText(stats.cpu_millicores?.mean)} <small>m</small></strong></div>
                    <div><span>CPU peak</span><strong>{numberText(stats.cpu_millicores?.max)} <small>m</small></strong></div>
                    <div><span>Memory mean</span><strong>{numberText(stats.memory_mib?.mean)} <small>Mi</small></strong></div>
                    <div><span>Memory peak</span><strong>{numberText(stats.memory_mib?.max)} <small>Mi</small></strong></div>
                  </div>
                  <SeriesChart rows={rows} valueKey="cpu_millicores" unit="m" title="Live CPU utilization" stepSeconds={15} />
                  <SeriesChart rows={rows} valueKey="memory_mib" unit="Mi" title="Live Memory working set" stepSeconds={15} />
                  <p className="data-note">Fresh Prometheus telemetry for container 'hpa-example' ({rows.length} aligned 15s observations).</p>
                </>
              ) : (
                <StateMessage empty="No live telemetry points returned yet from Prometheus." />
              )
            ) : (
              sectionErrors.series || sectionErrors.dataset
                ? <StateMessage error={sectionErrors.series || sectionErrors.dataset} />
                : loading && !rows.length
                  ? <StateMessage loading />
                  : rows.length && stats ? <>
                    <div className="summary-metrics">
                      <div><span>CPU mean</span><strong>{numberText(stats.cpu_millicores?.mean)} <small>m</small></strong></div>
                      <div><span>CPU peak</span><strong>{numberText(stats.cpu_millicores?.max)} <small>m</small></strong></div>
                      <div><span>Memory mean</span><strong>{numberText(stats.memory_mib?.mean)} <small>Mi</small></strong></div>
                      <div><span>Memory peak</span><strong>{numberText(stats.memory_mib?.max)} <small>Mi</small></strong></div>
                    </div>
                    <SeriesChart rows={rows} valueKey="cpu_millicores" unit="m" title="CPU utilization" stepSeconds={data.series?.step_seconds || 15} />
                    <SeriesChart rows={rows} valueKey="memory_mib" unit="Mi" title="Memory usage" stepSeconds={data.series?.step_seconds || 15} />
                    <p className="data-note">Historical experiment observations from the K8sight dataset; these are not live cluster metrics.</p>
                  </>
                  : <StateMessage empty="No observations available for this pattern." />
            )}
          </article>

          {/* PANEL 2: CLASSIFICATION */}
          <article className="panel classification-panel">
            <div className="panel-header">
              <div>
                <div className="eyebrow">{isLive ? "Live Workload Inference" : "Model evaluation metrics"}</div>
                <h3>{isLive ? "Pattern Classification" : "Class performance"}</h3>
              </div>
              <span className="model-label">{classifierName}</span>
            </div>
            {isLive ? (
              liveError ? (
                <StateMessage error={liveError} />
              ) : loading && !liveData ? (
                <StateMessage loading />
              ) : liveData?.classification ? (
                <>
                  <div className="classification-result">
                    <span>Predicted live pattern</span>
                    <strong style={{ color: "#8eb6ff" }}>{liveData.classification.predicted_pattern}</strong>
                  </div>
                  <div className="classification-metrics">
                    <div><span>Majority share</span><strong>{metricPercent(liveData.classification.majority_share)}</strong></div>
                    <div><span>Windows evaluated</span><strong>{liveData.classification.window_predictions?.length || 0}</strong></div>
                    <div><span>Confidence</span><strong>{liveData.classification.confidence ? metricPercent(liveData.classification.confidence) : "Heuristic"}</strong></div>
                  </div>
                  <p className="evidence-note">
                    <span style={{ display: "block", marginBottom: "6px" }}>
                      <strong>Active Classifier:</strong> Multi-run evaluated Logistic Regression (classifier_output_v1)
                    </span>
                    Classified from 16 extracted window features over {liveData.observed_samples} live Prometheus observations.
                  </p>
                </>
              ) : (
                <StateMessage empty="Live classification unavailable." />
              )
            ) : (
              sectionErrors.classification
                ? <StateMessage error={`Unable to load classification data. ${sectionErrors.classification}`} />
                : loading && !classifierMetrics
                  ? <StateMessage loading />
                  : classReport ? <>
                    <div className="classification-result"><span>Selected workload pattern</span><strong>{workload?.name || selected}</strong></div>
                    <div className="classification-metrics">
                      <div><span>Precision</span><strong>{metricPercent(classReport.precision)}</strong></div>
                      <div><span>Recall</span><strong>{metricPercent(classReport.recall)}</strong></div>
                      <div><span>F1 score</span><strong>{metricPercent(classReport["f1-score"])}</strong></div>
                    </div>
                    <p className="evidence-note">
                      {classifierMetrics?.validation?.scheme && (
                        <span style={{ display: "block", marginBottom: "6px" }}>
                          <strong>Validation:</strong> {classifierMetrics.validation.scheme}
                          {classifierMetrics.validation.zero_run_overlap ? " (zero run overlap)" : ""}
                        </span>
                      )}
                      {limitation || "Model evaluation metrics for the selected workload pattern."}
                    </p>
                  </>
                  : <StateMessage empty="Classification metrics for this class are unavailable." />
            )}
          </article>

          {/* PANEL 3: FORECASTING */}
          <article className="panel forecast-panel">
            <div className="panel-header">
              <div>
                <div className="eyebrow">{isLive ? "Live CPU Prediction" : "CPU forecast"}</div>
                <h3>Next 60 seconds</h3>
              </div>
              <span className="model-label">{isLive ? "Live Forecaster" : (forecastMetrics?.selected || "Forecast")}</span>
            </div>
            {isLive ? (
              liveError ? (
                <StateMessage error={liveError} />
              ) : loading && !liveData ? (
                <StateMessage loading />
              ) : liveData?.cpu_forecast && rows.length ? (
                <>
                  <div className="forecast-metrics">
                    <div><span>Horizon</span><strong>60 <small>s</small></strong></div>
                    <div><span>Steps</span><strong>4 <small>x 15s</small></strong></div>
                    <div><span>Mean next 60s</span><strong>{numberText(liveData.cpu_forecast.mean_next_60s, 2)} <small>m</small></strong></div>
                    <div><span>Peak next 60s</span><strong>{numberText(liveData.cpu_forecast.max_next_60s, 2)} <small>m</small></strong></div>
                  </div>
                  <SeriesChart rows={rows} valueKey="cpu_millicores" unit="m" title="Live CPU & 60s forecast" stepSeconds={15} forecast={forecastValues} />
                  <p className="evidence-note" style={{ marginTop: "8px" }}>
                    <strong>Note:</strong> CPU forecast generated using the multi-run evaluated forecaster. Memory forecasting is explicitly unavailable.
                  </p>
                </>
              ) : (
                <StateMessage empty="Live CPU forecast unavailable." />
              )
            ) : (
              sectionErrors.forecasting || sectionErrors.rightSizing
                ? <StateMessage error={`Unable to load forecast data. ${sectionErrors.forecasting || sectionErrors.rightSizing}`} />
                : loading && !forecastMetrics
                  ? <StateMessage loading />
                  : forecastMetrics && rows.length ? <>
                    <div className="forecast-metrics">
                      <div><span>Model</span><strong>{forecastMetrics.selected || "—"}</strong></div>
                      <div><span>MAE</span><strong>{numberText(forecastMetrics.mae, 2)} <small>m</small></strong></div>
                      <div><span>RMSE</span><strong>{numberText(forecastMetrics.rmse, 2)} <small>m</small></strong></div>
                      <div><span>Horizon</span><strong>60 <small>s</small></strong></div>
                    </div>
                    <SeriesChart rows={rows} valueKey="cpu_millicores" unit="m" title="Observed CPU and forecast" stepSeconds={data.series?.step_seconds || 15} forecast={forecastValues} />
                    {!forecastValues.length && <p className="data-note">No forecast values were included in the right-sizing output for this workload.</p>}
                    {data.forecasting?.limitation && <p className="evidence-note">{data.forecasting.limitation}</p>}
                  </>
                  : <StateMessage empty="Forecast metrics or historical CPU observations are unavailable." />
            )}
          </article>

          {/* PANEL 4: RIGHT-SIZING & GUIDANCE */}
          <article className="panel rightsizing-panel">
            <div className="panel-header">
              <div>
                <div className="eyebrow">{isLive ? "Live Guidance" : "Right-sizing"}</div>
                <h3>{isLive ? "Live Recommendation" : "Resource configuration"}</h3>
              </div>
              <span className="data-label">{isLive ? `Action: ${liveData?.recommendation?.action || "Evaluating"}` : "Existing recommendation"}</span>
            </div>
            {isLive ? (
              liveError ? (
                <StateMessage error={liveError} />
              ) : loading && !liveData ? (
                <StateMessage loading />
              ) : recommendation && comparison ? (
                <>
                  <div className="configuration-comparison">
                    <div className="configuration-card">
                      <div className="configuration-title">Live cluster configuration</div>
                      <div className="resource-row"><span>CPU request</span><strong>{comparison.static_cpu_request_mc} <small>m</small></strong></div>
                      <div className="resource-row"><span>CPU limit</span><strong>{comparison.static_cpu_limit_mc} <small>m</small></strong></div>
                      <div className="resource-row"><span>Memory request</span><strong>{comparison.static_mem_request_mib} <small>Mi</small></strong></div>
                      <div className="resource-row"><span>Memory limit</span><strong>{comparison.static_mem_limit_mib} <small>Mi</small></strong></div>
                    </div>
                    <div className="configuration-card recommended">
                      <div className="configuration-title">K8sight recommended</div>
                      <div className="resource-row"><span>CPU request</span><strong>{recommendation.cpu_request_mc ?? "—"} <small>m</small></strong></div>
                      <div className="resource-row"><span>CPU limit</span><strong>{recommendation.cpu_limit_mc ?? "—"} <small>m</small></strong></div>
                      <div className="resource-row"><span>Memory request</span><strong>{recommendation.memory_request_mib ?? recommendation.mem_request_mib ?? "—"} <small>Mi</small></strong></div>
                      <div className="resource-row"><span>Memory limit</span><strong>{recommendation.memory_limit_mib ?? recommendation.mem_limit_mib ?? "—"} <small>Mi</small></strong></div>
                    </div>
                  </div>
                  <div style={{ padding: "10px 0", fontSize: "0.82rem", color: "#bdd1f7" }}>
                    <div style={{ marginBottom: "6px" }}>
                      <strong>Action:</strong> <span style={{ color: comparison.action === "Increase" ? "#f87171" : comparison.action === "Reduce" ? "#4ade80" : "#fbbf24" }}>{comparison.action}</span> — {comparison.action_reason}
                    </div>
                    {comparison.safety_warnings?.length > 0 && (
                      <div style={{ color: "#fbbf24", fontSize: "0.78rem" }}>
                        ⚠️ {comparison.safety_warnings.join(" ")}
                      </div>
                    )}
                  </div>
                  <div className="chart-footnote" style={{ borderTop: "1px solid #1e293b", paddingTop: "8px" }}>
                    VPA & Robusta KRR comparisons remain saved historical reports; not applied automatically to live pods.
                  </div>
                </>
              ) : (
                <StateMessage empty="Live right-sizing recommendation unavailable." />
              )
            ) : (
              sectionErrors.rightSizing
                ? <StateMessage error={`Unable to load right-sizing data. ${sectionErrors.rightSizing}`} />
                : loading && !recommendation
                  ? <StateMessage loading />
                  : recommendation && comparison ? <>
                    <div className="configuration-comparison">
                      <div className="configuration-card">
                        <div className="configuration-title">Recorded baseline configuration</div>
                        <div className="resource-row"><span>CPU request</span><strong>{comparison.static_cpu_request_mc} <small>m</small></strong></div>
                        <div className="resource-row"><span>CPU limit</span><strong>{comparison.static_cpu_limit_mc} <small>m</small></strong></div>
                        <div className="resource-row"><span>Memory request</span><strong>{comparison.static_mem_request_mib} <small>Mi</small></strong></div>
                        <div className="resource-row"><span>Memory limit</span><strong>{comparison.static_mem_limit_mib} <small>Mi</small></strong></div>
                      </div>
                      <div className="configuration-card recommended">
                        <div className="configuration-title">K8sight recommendation</div>
                        <div className="resource-row"><span>CPU request</span><strong>{recommendation.cpu_request_mc ?? "—"} <small>m</small></strong></div>
                        <div className="resource-row"><span>CPU limit</span><strong>{recommendation.cpu_limit_mc ?? "—"} <small>m</small></strong></div>
                        <div className="resource-row"><span>Memory request</span><strong>{recommendation.mem_request_mib ?? "—"} <small>Mi</small></strong></div>
                        <div className="resource-row"><span>Memory limit</span><strong>{recommendation.mem_limit_mib ?? "—"} <small>Mi</small></strong></div>
                      </div>
                    </div>
                    <div className="risk-metrics">
                      <div><span>Limit-exceedance proxy (CPU)</span><strong>{metricPercent(comparison.throttle_risk_fraction_of_samples_over_static_limit)}</strong></div>
                      <div><span>Limit-exceedance proxy (RAM)</span><strong>{metricPercent(comparison.oom_risk_fraction_of_samples_over_static_mem_limit)}</strong></div>
                      <div><span>Low-utilization waste</span><strong>{metricPercent(comparison.waste_fraction_of_samples_under_20pct_of_static_request)}</strong></div>
                    </div>
                  </>
                  : <StateMessage empty="No right-sizing recommendation is available for this pattern." />
            )}
          </article>
        </div>
      </section>
      <footer className="dashboard-footer">K8sight · Kubernetes Workload Intelligence</footer>
    </div>
  );
}
