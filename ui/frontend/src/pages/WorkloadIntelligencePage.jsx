import React, { useEffect, useState, useMemo, useCallback } from "react";
import { useWorkload } from "../context/WorkloadContext";
import { api } from "../services/api";
import {
  IntelligenceIcon,
  CpuIcon,
  RefreshIcon,
  ShieldAlertIcon,
  ServerIcon,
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
  const {
    selectedNamespace,
    selectedDeploymentName,
    selectedContainer,
    availableContainers,
    isMultiContainer,
    isContainerSelectionRequired,
    selectContainer,
    isReferenceWorkload,
  } = useWorkload();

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

  const fetchLive = useCallback(() => {
    // Rule 3: Until a container is selected for multi-container workloads, do not call APIs
    if (isContainerSelectionRequired) {
      setLiveData(null);
      setLiveError(null);
      setLiveLoading(false);
      setRefreshing(false);
      return;
    }

    setRefreshing(true);
    setLiveLoading(true);
    api.liveIntelligence(selectedNamespace, selectedDeploymentName, selectedContainer)
      .then((res) => {
        if (res?.available === false) {
          setLiveError(res.reason || "Live intelligence unavailable for this workload");
          setLiveData(res);
        } else {
          setLiveData(res);
          setLiveError(null);
        }
      })
      .catch((err) => {
        setLiveError(err.message || "Failed to fetch live intelligence");
        setLiveData(null);
      })
      .finally(() => {
        setLiveLoading(false);
        setRefreshing(false);
      });
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, isContainerSelectionRequired]);

  // When selection changes (namespace, deployment, container), clear old data immediately to prevent showing stale results
  useEffect(() => {
    setLiveData(null);
    setLiveError(null);
    fetchLive();
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, fetchLive]);

  // Auto-refresh live telemetry every 15s
  useEffect(() => {
    if (isContainerSelectionRequired) return;
    const timer = setInterval(() => {
      fetchLive();
    }, 15000);
    return () => clearInterval(timer);
  }, [fetchLive, isContainerSelectionRequired]);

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

  const liveClassification = liveData?.classification || {};
  const liveForecast = liveData?.cpu_forecast || {};
  const activeContainerName = selectedContainer || (availableContainers.length === 1 ? availableContainers[0] : null);

  // Explorer metrics for selected pattern
  const currentPatternConfig = BENCHMARK_PATTERNS.find((p) => p.id === selectedPattern) || BENCHMARK_PATTERNS[0];
  const clfMetrics = explorerData.classification?.metrics;
  const perClass = clfMetrics?.selected_model_per_class || clfMetrics?.selected_model_test_metrics || {};
  const classReport = perClass[selectedPattern] || null;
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
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "16px", flexWrap: "wrap", gap: "10px" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`}>
                <span className="pulse-dot" /> {isReferenceWorkload ? "Live (Reference)" : "Live (Candidate)"}
              </span>
              {!isReferenceWorkload && (
                <span
                  className="badge badge-warning"
                  title="Cross-workload inference: model was trained on PHP-Apache reference telemetry and is experimental on this workload."
                >
                  Experimental ML
                </span>
              )}
              <h3 style={{ fontSize: "16px", fontWeight: "700", color: "var(--text-main)" }}>
                Live Workload Intelligence ({selectedDeploymentName || "php-apache"})
              </h3>
            </div>
            <p style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
              Real-time telemetry from container <code>{activeContainerName || "(selection required)"}</code> (namespace <code>{selectedNamespace}</code>) fed directly into inference models.
            </p>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={fetchLive}
            disabled={refreshing || isContainerSelectionRequired}
          >
            <RefreshIcon size={14} spinning={refreshing} />
            <span>{refreshing ? "Updating..." : "Refresh Live"}</span>
          </button>
        </div>

        {/* Inline Container Selector (Rule 7: Show only when multiple containers exist) */}
        {isMultiContainer && (
          <div style={{ display: "flex", alignItems: "center", gap: "10px", margin: "10px 0 18px 0", padding: "10px 14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)", flexWrap: "wrap" }}>
            <span style={{ fontSize: "12px", fontWeight: "600", color: "var(--text-main)" }}>Container:</span>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
              {availableContainers.map((cName) => {
                const isSelected = selectedContainer === cName;
                return (
                  <button
                    key={cName}
                    type="button"
                    onClick={() => selectContainer(cName)}
                    className={`btn ${isSelected ? "btn-primary" : "btn-secondary"}`}
                    style={{ padding: "4px 10px", fontSize: "12px" }}
                  >
                    {cName}
                    {isSelected && <span style={{ marginLeft: "4px", fontSize: "10px" }}>✓</span>}
                  </button>
                );
              })}
            </div>
            {isContainerSelectionRequired && (
              <span style={{ fontSize: "12px", color: "var(--warning)", fontStyle: "italic", marginLeft: "auto" }}>
                Explicit container selection required for multi-container workload
              </span>
            )}
          </div>
        )}

        {/* Multi-container selection required guidance */}
        {isContainerSelectionRequired ? (
          <div className="saas-card" style={{ padding: "36px", textAlign: "center", color: "var(--text-muted)" }}>
            <ServerIcon size={24} style={{ margin: "0 auto 8px auto", display: "block", color: "var(--warning)" }} />
            <h4 style={{ color: "var(--text-main)", marginBottom: "6px" }}>Container Selection Required</h4>
            <p style={{ fontSize: "13px", maxWidth: "520px", margin: "0 auto" }}>
              Deployment <strong>{selectedDeploymentName}</strong> contains {availableContainers.length} containers ({availableContainers.join(", ")}).
              Select a container above to generate workload intelligence and forecasting.
            </p>
          </div>
        ) : liveError ? (
          <div className="saas-alert saas-alert-danger">
            <ShieldAlertIcon size={18} />
            <div>
              <strong>Live Telemetry Warning:</strong> {liveError}
            </div>
          </div>
        ) : liveLoading ? (
          <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
            Analyzing real-time Prometheus telemetry for {selectedDeploymentName}...
          </div>
        ) : (
          <>
            {/* Incomplete Telemetry / Withheld Recommendation Diagnostics */}
            {liveData?.pod_diagnostics?.length > 0 && (
              <div className="saas-card" style={{ marginBottom: "20px" }}>
                <div className="saas-card-header">
                  <div>
                    <h4 className="saas-card-title">Per-Pod Telemetry Diagnostics</h4>
                    <span className="saas-card-subtitle">
                      Recommendation withheld: All active replicas must provide sufficient aligned telemetry
                    </span>
                  </div>
                  <span className="badge badge-warning">Recommendation Withheld</span>
                </div>
                <div className="saas-table-wrap">
                  <table className="saas-table">
                    <thead>
                      <tr>
                        <th>Pod Name</th>
                        <th>Aligned Observations</th>
                        <th>Status</th>
                        <th>Diagnostic Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {liveData.pod_diagnostics.map((pd) => (
                        <tr key={pd.pod_name}>
                          <td><code>{pd.pod_name}</code></td>
                          <td><strong>{pd.samples_count}</strong> / 8 minimum</td>
                          <td>
                            <span className={`badge ${pd.status === "ready" ? "badge-success" : "badge-danger"}`}>
                              {pd.status}
                            </span>
                          </td>
                          <td style={{ fontSize: "12px", color: "var(--text-muted)" }}>{pd.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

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
                  <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                    {!isReferenceWorkload && (
                      <span className="badge badge-warning" title="Trained on PHP-Apache reference dataset">
                        Experimental ML
                      </span>
                    )}
                    <span className="badge badge-primary">
                      {liveData?.observed_samples || 0} observations
                    </span>
                  </div>
                </div>

                <div style={{ padding: "16px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)", marginBottom: "16px" }}>
                  <span style={{ fontSize: "11px", textTransform: "uppercase", color: "var(--text-dim)", fontWeight: "600" }}>
                    Current Predicted Pattern
                  </span>
                  <div style={{ fontSize: "22px", fontWeight: "800", color: "var(--primary)", marginTop: "4px", textTransform: "capitalize" }}>
                    {liveClassification.predicted_pattern ? liveClassification.predicted_pattern.replace("_", " ") : "Observing"}
                  </div>
                  <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "4px" }}>
                    {liveClassification.majority_share
                      ? `Majority share: ${(liveClassification.majority_share * 100).toFixed(1)}% across ${liveClassification.window_predictions?.length || 0} evaluated windows.`
                      : liveClassification.replica_patterns
                        ? `Replica distribution: ${Object.entries(liveClassification.replica_patterns).map(([k, v]) => `${k} (${v})`).join(", ")}`
                        : "Awaiting window accumulation."}
                  </div>
                </div>

                <div style={{ fontSize: "12px", color: "var(--text-muted)", lineHeight: "1.5" }}>
                  <strong>Model Inference:</strong> Powered by <code>{liveClassification.model?.includes("RandomForest") ? "Random Forest V2 Workload Classifier" : (liveClassification.model || "Random Forest V2 Workload Classifier")}</code> using 16 extracted time-series features.
                  {liveData?.validation_status?.cross_workload_generalization === false && (
                    <span style={{ display: "block", marginTop: "4px", color: "var(--text-dim)" }}>
                      * Inference executed on non-reference workload. Accuracy is subject to generalizability advisory.
                    </span>
                  )}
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
                  <strong>Scope Note:</strong> Memory forecasting is not implemented; right-sizing uses observed memory P99 with safety headroom.
                </div>
              </div>
            </div>
          </>
        )}
      </section>

      {/* ========================================================================= */}
      {/* SECTION B: PHP-APACHE REFERENCE BENCHMARK RESULTS (Pattern Explorer) */}
      {/* ========================================================================= */}
      {isReferenceWorkload && (
        <section>
          <div style={{ marginBottom: "16px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span className="badge badge-neutral">Reference Benchmarks</span>
              <h3 style={{ fontSize: "16px", fontWeight: "700", color: "var(--text-main)" }}>
                PHP-Apache Reference Benchmark Results
              </h3>
            </div>
            <p style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
              These metrics represent multi-run held-out validation on the PHP-Apache reference dataset. They do not represent Node.js classification performance.
              <em> Selecting a pattern below inspects offline benchmark data across the 5 synthetic test patterns and does not alter live cluster operation.</em>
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
                <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Limit-Exceedance / Burst Proxy</span>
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
      )}
    </div>
  );
}
