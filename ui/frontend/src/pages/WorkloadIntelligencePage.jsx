import React, { useEffect, useState, useMemo } from "react";
import { api } from "../services/api";
import {
  IntelligenceIcon,
  CpuIcon,
  RefreshIcon,
  ShieldAlertIcon,
} from "../components/Icons";

const BENCHMARK_PATTERNS = [
  {
    id: "stable",
    name: "Stable",
    description: "Constant, low-variance load profile with steady traffic distribution.",
    config: "10 concurrent users, spawn rate 5/s",
    duration: "300s (5m)",
    burstRisk: "Low",
  },
  {
    id: "increasing",
    name: "Increasing",
    description: "Linearly ramping load testing gradual scaling response and memory leak behavior.",
    config: "5 -> 100 users ramped linearly over 10 minutes",
    duration: "600s (10m)",
    burstRisk: "Medium",
  },
  {
    id: "periodic",
    name: "Periodic",
    description: "Smooth sinusoidal load oscillation evaluating cyclic seasonality and predictive tracking.",
    config: "5-60 users oscillating smoothly with 120s cycle",
    duration: "600s (10m)",
    burstRisk: "Medium",
  },
  {
    id: "spike",
    name: "Spike",
    description: "Baseline load punctuated by a sudden sharp traffic burst lasting 60 seconds.",
    config: "5 baseline -> 80 users for 60s burst, then cooldown",
    duration: "360s (6m)",
    burstRisk: "High",
  },
  {
    id: "random_spike",
    name: "Random Spike",
    description: "Unpredictable random traffic bursts testing resilience against CFS throttling.",
    config: "8 baseline users with stochastic 20-45 user surges every 15s",
    duration: "600s (10m)",
    burstRisk: "Critical",
  },
];

function num(val, digits = 1) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function pct(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return `${(Number(val) * 100).toFixed(1)}%`;
}

export default function WorkloadIntelligencePage() {
  // Live Intelligence State
  const [liveData, setLiveData] = useState(null);
  const [liveLoading, setLiveLoading] = useState(true);
  const [liveError, setLiveError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  // Pattern Explorer State (Separated!)
  const [selectedPattern, setSelectedPattern] = useState("periodic");
  const [explorerData, setExplorerData] = useState({
    classification: null,
    forecasting: null,
    series: null,
    loading: false,
    error: null,
  });

  const fetchLive = () => {
    setRefreshing(true);
    api.liveIntelligence()
      .then((res) => {
        if (res?.available === false) {
          setLiveError(res.reason || "Live intelligence unavailable");
        } else {
          setLiveData(res);
          setLiveError(null);
        }
      })
      .catch((err) => setLiveError(err.message))
      .finally(() => {
        setLiveLoading(false);
        setRefreshing(false);
      });
  };

  useEffect(() => {
    fetchLive();
  }, []);

  // Fetch benchmark evaluation data when a pattern is selected in Explorer
  useEffect(() => {
    let active = true;
    setExplorerData((prev) => ({ ...prev, loading: true, error: null }));

    Promise.all([
      api.mlClassification(),
      api.mlForecasting(),
      api.monitoringSeries(selectedPattern),
    ])
      .then(([clf, fc, series]) => {
        if (!active) return;
        setExplorerData({
          classification: clf,
          forecasting: fc,
          series: series,
          loading: false,
          error: null,
        });
      })
      .catch((err) => {
        if (!active) return;
        setExplorerData((prev) => ({
          ...prev,
          loading: false,
          error: err.message,
        }));
      });

    return () => { active = false; };
  }, [selectedPattern]);

  const liveSeries = liveData?.telemetry_series || [];
  const liveClassification = liveData?.classification || {};
  const liveForecast = liveData?.cpu_forecast || {};

  // Explorer metrics for selected pattern
  const currentPatternConfig = BENCHMARK_PATTERNS.find((p) => p.id === selectedPattern) || BENCHMARK_PATTERNS[0];
  const clfMetrics = explorerData.classification?.metrics;
  const perClass = clfMetrics?.selected_model_per_class || clfMetrics?.selected_model_test_metrics || {};
  const classReport = perClass[selectedPattern] || null;
  const fcMetrics = explorerData.forecasting?.metrics;
  const histRows = explorerData.series?.rows || [];

  return (
    <div className="intelligence-page">
      {/* Page Header */}
      <div style={{ marginBottom: "24px" }}>
        <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)" }}>Workload Intelligence</h2>
        <p style={{ fontSize: "13px", color: "var(--text-muted)" }}>
          Real-time workload classification and forward forecasting alongside offline multi-run benchmark evaluations.
        </p>
      </div>

      {/* ========================================================================= */}
      {/* SECTION A: LIVE WORKLOAD INTELLIGENCE */}
      {/* ========================================================================= */}
      <section style={{ marginBottom: "36px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "16px" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span className="badge badge-success">
                <span className="pulse-dot" /> Live
              </span>
              <h3 style={{ fontSize: "16px", fontWeight: "700", color: "var(--text-main)" }}>
                Live Workload Intelligence (php-apache)
              </h3>
            </div>
            <p style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
              Real-time telemetry from container <code>hpa-example</code> fed directly into trained inference models.
            </p>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={fetchLive}
            disabled={refreshing}
          >
            <RefreshIcon size={14} spinning={refreshing} />
            <span>{refreshing ? "Updating..." : "Refresh Live"}</span>
          </button>
        </div>

        {liveError ? (
          <div className="saas-alert saas-alert-danger">
            <ShieldAlertIcon size={18} />
            <div>
              <strong>Live Telemetry Warning:</strong> {liveError}
            </div>
          </div>
        ) : liveLoading ? (
          <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
            Analyzing real-time Prometheus telemetry...
          </div>
        ) : (
          <div className="grid-cols-2">
            {/* Live Card 1: Pattern Detection & Evidence */}
            <div className="saas-card">
              <div className="saas-card-header">
                <div>
                  <h4 className="saas-card-title">
                    <IntelligenceIcon size={16} />
                    Live Pattern Detection
                  </h4>
                  <span className="saas-card-subtitle">
                    Sliding window evaluation (w=8, step=15s)
                  </span>
                </div>
                <span className="badge badge-primary">
                  {liveData?.observed_samples || 0} observations
                </span>
              </div>

              <div style={{ padding: "16px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)", marginBottom: "16px" }}>
                <span style={{ fontSize: "11px", textTransform: "uppercase", color: "var(--text-dim)", fontWeight: "600" }}>
                  Current Predicted Pattern
                </span>
                <div style={{ fontSize: "22px", fontWeight: "800", color: "var(--primary)", marginTop: "4px", textTransform: "capitalize" }}>
                  {liveClassification.predicted_pattern ? liveClassification.predicted_pattern.replace("_", " ") : "Observing"}
                </div>
                <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "4px" }}>
                  Majority share: <strong>{liveClassification.majority_share ? `${(liveClassification.majority_share * 100).toFixed(1)}%` : "—"}</strong> across {liveClassification.window_predictions?.length || 0} evaluated windows.
                </div>
              </div>

              <div style={{ fontSize: "12px", color: "var(--text-muted)", lineHeight: "1.5" }}>
                <strong>Evidence Observation:</strong> Workload exhibits {liveClassification.predicted_pattern === "random_spike" ? "intermittent burst behavior with sharp spikes" : "steady resource demand profile"}.
                Model utilizes multi-run evaluated logistic regression with 16 extracted time-series features.
              </div>
            </div>

            {/* Live Card 2: 60-Second Forward CPU Forecast */}
            <div className="saas-card">
              <div className="saas-card-header">
                <div>
                  <h4 className="saas-card-title">
                    <CpuIcon size={16} />
                    60-Second Forward CPU Forecast
                  </h4>
                  <span className="saas-card-subtitle">
                    Multi-run walk-forward prediction
                  </span>
                </div>
                <span className="badge badge-warning">Next 60s</span>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: "10px", marginBottom: "16px" }}>
                <div style={{ padding: "12px", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Mean 60s</span>
                  <strong style={{ fontSize: "18px", color: "var(--text-main)" }}>{num(liveForecast.mean_next_60s, 1)}m</strong>
                </div>
                <div style={{ padding: "12px", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Peak 60s</span>
                  <strong style={{ fontSize: "18px", color: "var(--text-main)" }}>{num(liveForecast.max_next_60s, 1)}m</strong>
                </div>
                <div style={{ padding: "12px", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Horizon</span>
                  <strong style={{ fontSize: "18px", color: "var(--text-main)" }}>4 x 15s</strong>
                </div>
              </div>

              {liveForecast.values?.length > 0 && (
                <div style={{ marginBottom: "12px" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-dim)", textTransform: "uppercase", fontWeight: "600", display: "block", marginBottom: "6px" }}>
                    Projected Step Values
                  </span>
                  <div style={{ display: "flex", gap: "8px" }}>
                    {liveForecast.values.map((v, idx) => (
                      <span key={idx} className="badge badge-neutral" style={{ flex: 1, justifyContent: "center" }}>
                        +{(idx + 1) * 15}s: <strong>{num(v, 1)}m</strong>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ fontSize: "12px", color: "var(--text-muted)", lineHeight: "1.4" }}>
                <strong>Scope Note:</strong> Memory forecasting is not implemented; right-sizing uses historical memory P99 with safety headroom.
              </div>
            </div>
          </div>
        )}
      </section>

      {/* ========================================================================= */}
      {/* SECTION B: WORKLOAD PATTERN EXPLORER */}
      {/* ========================================================================= */}
      <section>
        <div style={{ marginBottom: "16px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span className="badge badge-neutral">Historical Benchmarks</span>
            <h3 style={{ fontSize: "16px", fontWeight: "700", color: "var(--text-main)" }}>
              Workload Pattern Explorer
            </h3>
          </div>
          <p style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
            Inspect offline benchmark datasets and evaluation metrics across the 5 synthetic test patterns.
            <em> Note: Selecting a pattern below inspects historical data and does not alter live cluster operation.</em>
          </p>
        </div>

        {/* Pattern Selection Buttons */}
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginBottom: "20px" }}>
          {BENCHMARK_PATTERNS.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`btn ${selectedPattern === p.id ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setSelectedPattern(p.id)}
            >
              <span>{p.name}</span>
            </button>
          ))}
        </div>

        {/* Explorer Detail Card */}
        <div className="saas-card">
          <div className="saas-card-header">
            <div>
              <h4 className="saas-card-title">
                Pattern: {currentPatternConfig.name}
              </h4>
              <p className="saas-card-subtitle">{currentPatternConfig.description}</p>
            </div>
            <span className="badge badge-neutral">Duration: {currentPatternConfig.duration}</span>
          </div>

          <div className="grid-cols-3" style={{ marginBottom: "20px" }}>
            <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
              <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Locust Load Config</span>
              <strong style={{ fontSize: "13px", color: "var(--text-main)", marginTop: "4px", display: "block" }}>
                {currentPatternConfig.config}
              </strong>
            </div>

            <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
              <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Throttle / Burst Risk</span>
              <strong style={{ fontSize: "13px", marginTop: "4px", display: "block", color: currentPatternConfig.burstRisk === "Critical" ? "var(--danger)" : currentPatternConfig.burstRisk === "High" ? "var(--warning)" : "var(--success)" }}>
                {currentPatternConfig.burstRisk}
              </strong>
            </div>

            <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
              <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Test Set Observations</span>
              <strong style={{ fontSize: "13px", color: "var(--text-main)", marginTop: "4px", display: "block" }}>
                {histRows.length ? `${histRows.length} samples` : "15 multi-runs"}
              </strong>
            </div>
          </div>

          {/* Model Validation Scores for this class */}
          <div style={{ marginBottom: "20px" }}>
            <h5 style={{ fontSize: "13px", fontWeight: "600", color: "var(--text-main)", marginBottom: "12px" }}>
              Multi-Run Held-Out Validation Performance
            </h5>
            {classReport ? (
              <div className="grid-cols-3">
                <div style={{ padding: "12px", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Precision</span>
                  <span style={{ fontSize: "18px", fontWeight: "700", color: "var(--primary)" }}>{pct(classReport.precision)}</span>
                </div>
                <div style={{ padding: "12px", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Recall</span>
                  <span style={{ fontSize: "18px", fontWeight: "700", color: "var(--primary)" }}>{pct(classReport.recall)}</span>
                </div>
                <div style={{ padding: "12px", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>F1-Score</span>
                  <span style={{ fontSize: "18px", fontWeight: "700", color: "var(--primary)" }}>{pct(classReport["f1-score"])}</span>
                </div>
              </div>
            ) : (
              <p style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                Held-out evaluation metrics available across multi-run benchmark suite.
              </p>
            )}
          </div>

          <div style={{ fontSize: "12px", color: "var(--text-dim)", borderTop: "1px solid var(--border-subtle)", paddingTop: "12px" }}>
            Validation Scheme: Group-aware train/test split ensuring zero run leakage between training and testing observations.
          </div>
        </div>
      </section>
    </div>
  );
}
