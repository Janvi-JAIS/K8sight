import React, { useEffect, useState, useMemo } from "react";
import { Link } from "react-router-dom";
import { api, GRAFANA_URL } from "../services/api";
import {
  CpuIcon,
  ServerIcon,
  IntelligenceIcon,
  RecommendationsIcon,
  ComparisonIcon,
  ExternalLinkIcon,
  ShieldAlertIcon,
  RefreshIcon,
} from "../components/Icons";

function num(val, digits = 1) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function pct(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return `${(Number(val) * 100).toFixed(1)}%`;
}

export default function DashboardPage() {
  const [liveData, setLiveData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastRefreshed, setLastRefreshed] = useState(null);

  const fetchLiveTelemetry = () => {
    setRefreshing(true);
    api.liveIntelligence()
      .then((res) => {
        if (res?.available === false) {
          setError(res.reason || "Live intelligence unavailable");
        } else {
          setLiveData(res);
          setError(null);
          setLastRefreshed(new Date().toLocaleTimeString());
        }
      })
      .catch((err) => {
        setError(err.message);
      })
      .finally(() => {
        setLoading(false);
        setRefreshing(false);
      });
  };

  useEffect(() => {
    fetchLiveTelemetry();
    // Auto-refresh live telemetry every 15 seconds to match Prometheus scrape step
    const interval = setInterval(fetchLiveTelemetry, 15000);
    return () => clearInterval(interval);
  }, []);

  const baseline = liveData?.static_baseline || {
    cpu_request_mc: 200,
    cpu_limit_mc: 500,
    mem_request_mib: 64,
    mem_limit_mib: 128,
  };

  const series = liveData?.telemetry_series || [];
  const latestMetric = liveData?.latest_metrics || {
    cpu_millicores: null,
    memory_mib: null,
    cpu_utilization_pct: null,
    memory_utilization_pct: null,
  };

  const classification = liveData?.classification || {};
  const forecast = liveData?.cpu_forecast || {};
  const recommendation = liveData?.recommendation?.recommended || {};
  const action = liveData?.recommendation?.action || "Evaluating";
  const actionReason = liveData?.recommendation?.action_reason || "Analyzing telemetry...";
  const safetyWarnings = liveData?.recommendation?.safety_warnings || [];

  // SVG Chart Calculation - Scaled for full horizontal space
  const chartPoints = useMemo(() => {
    const width = 960;
    const height = 220;
    const pad = { top: 15, right: 58, bottom: 25, left: 45 };

    if (!series.length) {
      return {
        cpuPath: "",
        memPath: "",
        forecastPath: "",
        maxCpu: 0.5,
        maxMem: 128,
        peakCpu: 0,
        cpuAxisLabel: "0.5m",
        lastHistoryX: pad.left,
        width,
        height,
        pad,
      };
    }

    const cpuVals = series.map((s) => Number(s?.cpu_millicores)).filter((v) => Number.isFinite(v) && v >= 0);
    const memVals = series.map((s) => Number(s?.memory_mib)).filter((v) => Number.isFinite(v) && v >= 0);
    const forecastVals = (forecast.values || []).map((v) => Number(v)).filter((v) => Number.isFinite(v) && v >= 0);

    const peakCpu = Math.max(0, ...cpuVals, ...forecastVals);
    const maxCpu = Math.max(0.5, peakCpu * 1.15);

    const peakMem = Math.max(0, ...memVals);
    const maxMem = Math.max(128, peakMem * 1.15);

    const cpuAxisLabel = maxCpu < 1
      ? (Number(maxCpu.toFixed(1)) === Number(maxCpu.toFixed(2)) ? `${num(maxCpu, 1)}m` : `${num(maxCpu, 2)}m`)
      : maxCpu < 10
        ? `${num(maxCpu, 1)}m`
        : `${num(maxCpu, 0)}m`;

    const totalSteps = series.length + forecastVals.length;
    const stepX = (width - pad.left - pad.right) / Math.max(1, totalSteps - 1);
    const plotHeight = height - pad.top - pad.bottom;

    const cpuCoords = series.map((s, i) => {
      const rawVal = Number(s?.cpu_millicores);
      const val = Number.isFinite(rawVal) ? Math.max(0, rawVal) : 0;
      const x = pad.left + i * stepX;
      const y = height - pad.bottom - (val / maxCpu) * plotHeight;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    });

    const memCoords = series.map((s, i) => {
      const rawVal = Number(s?.memory_mib);
      const val = Number.isFinite(rawVal) ? Math.max(0, rawVal) : 0;
      const x = pad.left + i * stepX;
      const y = height - pad.bottom - (val / maxMem) * plotHeight;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    });

    let forecastPath = "";
    if (forecastVals.length && series.length) {
      const lastHistX = pad.left + (series.length - 1) * stepX;
      const rawLastVal = Number(series[series.length - 1]?.cpu_millicores);
      const lastHistVal = Number.isFinite(rawLastVal) ? Math.max(0, rawLastVal) : 0;
      const lastHistY = height - pad.bottom - (lastHistVal / maxCpu) * plotHeight;
      const fPoints = forecastVals.map((v, i) => {
        const rawVal = Number(v);
        const val = Number.isFinite(rawVal) ? Math.max(0, rawVal) : lastHistVal;
        const x = lastHistX + (i + 1) * stepX;
        const y = height - pad.bottom - (val / maxCpu) * plotHeight;
        return `L${x.toFixed(1)},${y.toFixed(1)}`;
      });
      forecastPath = `M${lastHistX.toFixed(1)},${lastHistY.toFixed(1)} ${fPoints.join(" ")}`;
    }

    return {
      cpuPath: cpuCoords.join(" "),
      memPath: memCoords.join(" "),
      forecastPath,
      maxCpu,
      maxMem,
      peakCpu,
      cpuAxisLabel,
      lastHistoryX: pad.left + (series.length - 1) * stepX,
      width,
      height,
      pad,
    };
  }, [series, forecast]);

  return (
    <div className="dashboard-content">
      {/* Top Banner / Controls */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "22px" }}>
        <div>
          <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)" }}>Live Workload & Intelligence</h2>
          <p style={{ fontSize: "13px", color: "var(--text-muted)" }}>
            Telemetry, pattern classification, 60s CPU forecast, and recommendations for <strong>php-apache</strong>.
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          {lastRefreshed && (
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              Updated {lastRefreshed}
            </span>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={fetchLiveTelemetry}
            disabled={refreshing}
            title="Fetch latest Prometheus telemetry"
          >
            <RefreshIcon size={14} spinning={refreshing} />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="saas-alert saas-alert-danger">
          <ShieldAlertIcon size={18} />
          <div>
            <strong>Telemetry Notice:</strong> {error}
          </div>
        </div>
      )}

      {/* 4 Stat Cards */}
      <div className="grid-cols-4">
        {/* Card 1: CPU Usage */}
        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">CPU Utilization</span>
            <div className="stat-icon">
              <CpuIcon size={18} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value">{num(latestMetric.cpu_millicores, 1)}</span>
            <span className="stat-unit">m (cores)</span>
          </div>
          <div className="stat-footer">
            <span className="badge badge-primary">{num(latestMetric.cpu_utilization_pct, 1)}% of request</span>
            <span>Req: {baseline.cpu_request_mc}m</span>
          </div>
        </div>

        {/* Card 2: Memory Usage */}
        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Memory Working Set</span>
            <div className="stat-icon">
              <ServerIcon size={18} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value">{num(latestMetric.memory_mib, 1)}</span>
            <span className="stat-unit">MiB</span>
          </div>
          <div className="stat-footer">
            <span className="badge badge-primary">{num(latestMetric.memory_utilization_pct, 1)}% of request</span>
            <span>Req: {baseline.mem_request_mib}Mi</span>
          </div>
        </div>

        {/* Card 3: Detected Pattern */}
        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Detected Pattern</span>
            <div className="stat-icon">
              <IntelligenceIcon size={18} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value" style={{ fontSize: "20px", textTransform: "capitalize" }}>
              {classification.predicted_pattern ? classification.predicted_pattern.replace("_", " ") : "Observing"}
            </span>
          </div>
          <div className="stat-footer">
            <span className="badge badge-success">
              {classification.majority_share ? `${(classification.majority_share * 100).toFixed(0)}% majority` : "Sliding window"}
            </span>
            <span>{classification.window_predictions?.length || 0} windows</span>
          </div>
        </div>

        {/* Card 4: Sizing Action */}
        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Right-Sizing Action</span>
            <div className="stat-icon">
              <RecommendationsIcon size={18} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value" style={{
              color: action === "Increase" ? "var(--danger)" : action === "Reduce" ? "var(--success)" : "var(--warning)"
            }}>
              {action}
            </span>
          </div>
          <div className="stat-footer">
            <span className="badge badge-neutral">Advisory only</span>
            <span>Req: {recommendation.cpu_request_mc ? `${recommendation.cpu_request_mc}m` : "—"}</span>
          </div>
        </div>
      </div>

      {/* Expanded Live Telemetry & 60s Forecast Chart */}
      <div className="saas-card" style={{ marginBottom: "24px" }}>
        <div className="saas-card-header">
          <div>
            <h3 className="saas-card-title">Live Telemetry & 60s Forecast</h3>
            <p className="saas-card-subtitle">
              Real-time Prometheus observations (15s cadence) with appended multi-run CPU forecast.
            </p>
          </div>
          <div className="chart-legend">
            <span><span className="legend-dot" style={{ backgroundColor: "var(--chart-cpu, #38bdf8)" }} /> CPU (m)</span>
            <span><span className="legend-dot" style={{ backgroundColor: "var(--warning)" }} /> 60s Forecast</span>
            <span><span className="legend-dot" style={{ backgroundColor: "var(--chart-mem, #c084fc)" }} /> Memory (MiB)</span>
          </div>
        </div>

        {loading ? (
          <div style={{ padding: "40px 0", textAlign: "center", color: "var(--text-muted)" }}>
            Loading live telemetry from Prometheus...
          </div>
        ) : !series.length ? (
          <div style={{ padding: "40px 0", textAlign: "center", color: "var(--text-muted)" }}>
            No telemetry samples available. Verify Prometheus connection on port 9090.
          </div>
        ) : (
          <div>
            <svg viewBox={`0 0 ${chartPoints.width} ${chartPoints.height}`} className="saas-chart-svg">
              {/* Horizontal gridlines */}
              <line x1={chartPoints.pad.left} x2={chartPoints.width - chartPoints.pad.right} y1={chartPoints.pad.top} y2={chartPoints.pad.top} className="chart-grid-line" />
              <line x1={chartPoints.pad.left} x2={chartPoints.width - chartPoints.pad.right} y1={chartPoints.height / 2} y2={chartPoints.height / 2} className="chart-grid-line" />
              <line x1={chartPoints.pad.left} x2={chartPoints.width - chartPoints.pad.right} y1={chartPoints.height - chartPoints.pad.bottom} y2={chartPoints.height - chartPoints.pad.bottom} className="chart-grid-line" />

              {/* Y-axis labels (Left: CPU, Right: Memory) */}
              <text x="5" y={chartPoints.pad.top + 5} className="chart-axis-text">{chartPoints.cpuAxisLabel}</text>
              <text x="5" y={chartPoints.height - chartPoints.pad.bottom} className="chart-axis-text">0m</text>
              <text x={chartPoints.width - 6} y={chartPoints.pad.top + 5} textAnchor="end" className="chart-axis-text">{num(chartPoints.maxMem, 0)} MiB</text>
              <text x={chartPoints.width - 6} y={chartPoints.height - chartPoints.pad.bottom} textAnchor="end" className="chart-axis-text">0 MiB</text>

              {/* Historical Curves */}
              <path d={chartPoints.memPath} className="chart-line-mem" />
              <path d={chartPoints.cpuPath} className="chart-line-cpu" />

              {/* Forecast divider & curve */}
              {chartPoints.forecastPath && (
                <>
                  <line
                    x1={chartPoints.lastHistoryX}
                    x2={chartPoints.lastHistoryX}
                    y1={chartPoints.pad.top}
                    y2={chartPoints.height - chartPoints.pad.bottom}
                    stroke="var(--border-subtle)"
                    strokeWidth="1.5"
                    strokeDasharray="2 2"
                  />
                  <path d={chartPoints.forecastPath} className="chart-line-forecast" />
                </>
              )}

              {/* X-axis labels */}
              <text x={chartPoints.pad.left} y={chartPoints.height - 6} className="chart-axis-text">T-10m</text>
              <text x={chartPoints.lastHistoryX - 10} y={chartPoints.height - 6} className="chart-axis-text">Now</text>
              {chartPoints.forecastPath && (
                <text x={chartPoints.width - chartPoints.pad.right - 25} y={chartPoints.height - 6} className="chart-axis-text">+60s</text>
              )}
            </svg>

            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px", color: "var(--text-muted)", marginTop: "12px", paddingTop: "10px", borderTop: "1px solid var(--border-subtle)" }}>
              <span>Actual Usage vs Limit: Peak CPU {num(chartPoints.peakCpu, chartPoints.peakCpu < 1 ? 2 : 1)}m / Limit {baseline.cpu_limit_mc}m</span>
              <span>Memory forecasting is not supported (CPU only)</span>
            </div>
          </div>
        )}
      </div>

      {/* Bottom Optimization Summary Strip */}
      <div className="saas-card">
        <div className="saas-card-header">
          <div>
            <h3 className="saas-card-title">
              <RecommendationsIcon size={18} />
              Resource Optimization Summary
            </h3>
            <p className="saas-card-subtitle">
              Comparing live deployed container settings with K8sight advisory recommendation.
            </p>
          </div>
          <div style={{ display: "flex", gap: "10px" }}>
            <Link to="/comparison" className="btn btn-secondary">
              <ComparisonIcon size={15} />
              <span>Compare Baselines</span>
            </Link>
            <Link to="/recommendations" className="btn btn-primary">
              <span>View Full Recommendations &rarr;</span>
            </Link>
          </div>
        </div>

        <div className="grid-cols-4" style={{ marginBottom: "16px" }}>
          <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>Current Allocation</span>
            <div style={{ fontSize: "15px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
              {baseline.cpu_request_mc}m / {baseline.cpu_limit_mc}m CPU
            </div>
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              {baseline.mem_request_mib}Mi / {baseline.mem_limit_mib}Mi RAM
            </span>
          </div>

          <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>K8sight Recommended</span>
            <div style={{ fontSize: "15px", fontWeight: "700", color: "var(--primary)", marginTop: "4px" }}>
              {recommendation.cpu_request_mc ?? "—"}m / {recommendation.cpu_limit_mc ?? "—"}m CPU
            </div>
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              {recommendation.memory_request_mib ?? recommendation.mem_request_mib ?? "—"}Mi / {recommendation.memory_limit_mib ?? recommendation.mem_limit_mib ?? "—"}Mi RAM
            </span>
          </div>

          <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>Proposed Action</span>
            <div style={{ fontSize: "15px", fontWeight: "700", marginTop: "4px", color: action === "Increase" ? "var(--danger)" : action === "Reduce" ? "var(--success)" : "var(--warning)" }}>
              {action}
            </div>
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              Advisory recommendation
            </span>
          </div>

          <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>Target Workload</span>
            <div style={{ fontSize: "15px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
              php-apache
            </div>
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              container: hpa-example
            </span>
          </div>
        </div>

        <div style={{ fontSize: "13px", color: "var(--text-muted)", lineHeight: "1.5" }}>
          <strong>Policy Rationale:</strong> {actionReason}
          {safetyWarnings.length > 0 && (
            <div style={{ color: "var(--warning)", marginTop: "6px" }}>
              ⚠️ {safetyWarnings.join(" ")}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
