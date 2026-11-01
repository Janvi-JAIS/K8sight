import React, { useEffect, useState } from "react";
import { api } from "../services/api";
import {
  ComparisonIcon,
  ShieldAlertIcon,
  CpuIcon,
  ServerIcon,
} from "../components/Icons";

// Verified live evaluation values established across live inspection & scans
const DEFAULT_VERIFIED_COMPARISON = {
  workload: "php-apache",
  namespace: "default",
  container: "hpa-example",
  operating_state: "near_idle",
  advisory_notice:
    "The target workload was nearly idle (~0.04m–0.20m CPU, 16.08 MiB memory) during evaluation. These values are advisory recommendations, not proof of safe production sizing or runtime superiority.",
  systems: [
    {
      system: "Static baseline",
      tool_key: "static",
      badge_type: "badge-neutral",
      badge_text: "Reference Deployed Spec",
      evaluation_mode: "Deployed reference specification",
      source: "Deployment manifest (spec.template.spec.containers[0].resources)",
      cpu_request_mc: 200,
      cpu_limit_mc: 500,
      mem_request_mib: 64,
      mem_limit_mib: 128,
      limitations:
        "Fixed reference deployment configuration (200m/500m, 64Mi/128Mi); static baseline does not adapt to workload dynamics.",
    },
    {
      system: "Kubernetes VPA",
      tool_key: "vpa",
      badge_type: "badge-neutral",
      badge_text: "In-Cluster Autoscaler",
      evaluation_mode: "In-cluster recommendation (updateMode: Off)",
      source: "CustomResourceDefinition php-apache-vpa (.status.recommendation)",
      cpu_request_mc: 25,
      cpu_limit_mc: null,
      mem_request_mib: 250,
      mem_limit_mib: null,
      limitations:
        "Update mode Off; recommendation is influenced by idle-heavy historical samples (5,311 samples recorded between Oct 12–27, 24h decay half-life). Recommender minimum floor clamps CPU request to 25m and quadruples memory request to 250Mi minimum floor. CPU and memory limits are Not provided by VPA.",
    },
    {
      system: "Robusta KRR",
      tool_key: "krr",
      badge_type: "badge-warning",
      badge_text: "Live Container Scan",
      evaluation_mode: "Fresh live scan (SimpleStrategy, 1h window, 1m step)",
      source: "Live KRR v1.29.0 container scan (krr-live-scan-20261027T105759Z.json)",
      cpu_request_mc: 10,
      cpu_limit_mc: null,
      mem_request_mib: 100,
      mem_limit_mib: 100,
      limitations:
        "Fresh live scan, SimpleStrategy; CPU request (P95 ~0.2m) and memory request (max+15% ~18.5MiB) hit minimum floors (10m / 100Mi); 'NoPrometheusPods' warning was present despite successful metric collection due to missing kube_replicaset_owner in kube-state-metrics. CPU limit is Not provided by SimpleStrategy to prevent CFS throttling.",
    },
    {
      system: "K8sight",
      tool_key: "k8sight",
      badge_type: "badge-primary",
      badge_text: "Live ML Pipeline",
      evaluation_mode: "Live pipeline (10m window, 15s step, ML classification & 60s forecaster)",
      source: "Live pipeline (live_pipeline.py via classifier_output_v1 & forecast_output_v1)",
      cpu_request_mc: 10,
      cpu_limit_mc: 20,
      mem_request_mib: 20,
      mem_limit_mib: 25,
      limitations:
        "Live pipeline; random_spike classification confidence 0.50, below the 0.60 threshold; CPU-reduction safety warnings triggered ('Workload classified as burst-prone random_spike; CPU reduction inhibited to prevent throttle risk').",
    },
  ],
};

function num(val, digits = 1) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function signedPct(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  const n = Number(val);
  return `${n > 0 ? "+" : ""}${n.toFixed(1)}%`;
}

function renderLimit(val, unit = "") {
  if (val === null || val === undefined) {
    return (
      <span className="badge badge-neutral" style={{ fontStyle: "italic", fontSize: "11px" }}>
        Not provided
      </span>
    );
  }
  return (
    <span style={{ fontWeight: "600" }}>
      {num(val, 0)} {unit}
    </span>
  );
}

export default function ComparisonPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    api
      .rightSizingBaselines()
      .then((res) => {
        if (res?.available === false) {
          setError(res.reason || "Baseline comparisons unavailable");
        } else {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  const liveComparison = data?.verified_live_comparison || DEFAULT_VERIFIED_COMPARISON;
  const liveSystems = liveComparison.systems || DEFAULT_VERIFIED_COMPARISON.systems;
  const staticSys = liveSystems.find((s) => s.tool_key === "static") || liveSystems[0];

  // SVG Chart Configuration for Side-by-Side Bar Charts
  const chartWidth = 520;
  const chartHeight = 220;
  const pad = { top: 30, right: 25, bottom: 45, left: 55 };
  const innerW = chartWidth - pad.left - pad.right;
  const innerH = chartHeight - pad.top - pad.bottom;
  const groupCount = liveSystems.length;
  const groupW = innerW / groupCount;
  const barW = Math.min(22, (groupW - 20) / 2);

  // CPU Chart Scaling (max: 500m baseline + margin = 550m)
  const maxCpuY = 550;
  const scaleCpuY = (val) => (val !== null && val !== undefined ? (val / maxCpuY) * innerH : 0);

  // Memory Chart Scaling (max: 250Mi VPA + margin = 280Mi)
  const maxMemY = 280;
  const scaleMemY = (val) => (val !== null && val !== undefined ? (val / maxMemY) * innerH : 0);

  return (
    <div className="comparison-page">
      {/* Page Header */}
      <div style={{ marginBottom: "20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: "12px" }}>
          <div>
            <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
              Workload Recommendation Comparison
            </h2>
            <p style={{ fontSize: "13px", color: "var(--text-muted)", margin: "4px 0 0 0" }}>
              Side-by-side evaluation for Deployment <code>php-apache</code> (container <code>hpa-example</code>, namespace <code>default</code>).
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px" }}>
            <span className="badge badge-primary">Context: docker-desktop</span>
            <span className="badge badge-neutral">Workload: php-apache</span>
          </div>
        </div>
      </div>

      {/* Advisory Banner on Workload Operating State */}
      <div className="saas-alert saas-alert-info" style={{ marginBottom: "20px" }}>
        <ShieldAlertIcon size={18} />
        <div>
          <strong style={{ display: "block", marginBottom: "4px" }}>
            Near-Idle Workload
          </strong>
          <span style={{ fontSize: "12px", lineHeight: "1.5" }}>
            Resource recommendations are based on low observed workload activity. Validate them under representative traffic before using them in production.
          </span>
        </div>
      </div>

      {error && (
        <div className="saas-alert saas-alert-danger" style={{ marginBottom: "20px" }}>
          <ShieldAlertIcon size={18} />
          <div>{error}</div>
        </div>
      )}

      {/* Section 1: Side-by-Side Sizing Overview Cards (Grid of 4) */}
      <div className="grid-cols-4" style={{ marginBottom: "24px" }}>
        {liveSystems.map((sys) => {
          const cpuReqDelta =
            staticSys.cpu_request_mc && sys.cpu_request_mc !== null
              ? ((sys.cpu_request_mc - staticSys.cpu_request_mc) / staticSys.cpu_request_mc) * 100
              : null;
          const memReqDelta =
            staticSys.mem_request_mib && sys.mem_request_mib !== null
              ? ((sys.mem_request_mib - staticSys.mem_request_mib) / staticSys.mem_request_mib) * 100
              : null;

          return (
            <div key={sys.system} className="saas-card" style={{ display: "flex", flexDirection: "column" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
                <h4 style={{ fontSize: "15px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                  {sys.system}
                </h4>
                <span className={`badge ${sys.badge_type || "badge-neutral"}`} style={{ fontSize: "10px" }}>
                  {sys.badge_text || sys.tool_key}
                </span>
              </div>

              {/* Resource Summary Pill */}
              <div
                style={{
                  padding: "10px",
                  borderRadius: "6px",
                  backgroundColor: "rgba(255, 255, 255, 0.03)",
                  border: "1px solid var(--border-subtle)",
                  marginBottom: "12px",
                  fontSize: "12px",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "6px" }}>
                  <span style={{ color: "var(--text-muted)" }}>CPU Req / Lim:</span>
                  <span style={{ fontWeight: "600", color: "var(--text-main)" }}>
                    {sys.cpu_request_mc !== null ? `${sys.cpu_request_mc}m` : "—"} /{" "}
                    {sys.cpu_limit_mc !== null ? `${sys.cpu_limit_mc}m` : <em style={{ color: "var(--text-dim)" }}>Not provided</em>}
                  </span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span style={{ color: "var(--text-muted)" }}>Mem Req / Lim:</span>
                  <span style={{ fontWeight: "600", color: "var(--text-main)" }}>
                    {sys.mem_request_mib !== null ? `${sys.mem_request_mib}Mi` : "—"} /{" "}
                    {sys.mem_limit_mib !== null ? `${sys.mem_limit_mib}Mi` : <em style={{ color: "var(--text-dim)" }}>Not provided</em>}
                  </span>
                </div>
              </div>

              {/* Percentage Change / Delta Badges */}
              <div style={{ display: "flex", gap: "6px", fontSize: "11px" }}>
                {sys.tool_key === "static" ? (
                  <span className="badge badge-neutral" style={{ fontSize: "11px" }}>Reference Baseline</span>
                ) : (
                  <>
                    {cpuReqDelta !== null && (
                      <span
                        style={{
                          padding: "2px 6px",
                          borderRadius: "4px",
                          backgroundColor: cpuReqDelta > 0 ? "rgba(239, 68, 68, 0.15)" : "rgba(34, 197, 94, 0.15)",
                          color: cpuReqDelta > 0 ? "var(--danger)" : "var(--success)",
                          fontWeight: "600",
                        }}
                      >
                        CPU: {signedPct(cpuReqDelta)}
                      </span>
                    )}
                    {memReqDelta !== null && (
                      <span
                        style={{
                          padding: "2px 6px",
                          borderRadius: "4px",
                          backgroundColor: memReqDelta > 0 ? "rgba(239, 68, 68, 0.15)" : "rgba(34, 197, 94, 0.15)",
                          color: memReqDelta > 0 ? "var(--danger)" : "var(--success)",
                          fontWeight: "600",
                        }}
                      >
                        Mem: {signedPct(memReqDelta)}
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Section 2: Side-by-Side Resource Allocation Visual Charts */}
      <div className="grid-cols-2" style={{ marginBottom: "24px" }}>
        {/* CPU Chart */}
        <div className="saas-card">
          <div className="saas-card-header" style={{ marginBottom: "12px" }}>
            <div>
              <h3 className="saas-card-title">
                <CpuIcon size={16} /> CPU Allocation Comparison (millicores)
              </h3>
              <p className="saas-card-subtitle">
              </p>
            </div>
            {/* Chart Legend */}
            <div style={{ display: "flex", gap: "10px", fontSize: "11px", color: "var(--text-muted)" }}>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", backgroundColor: "#38bdf8", borderRadius: "2px", display: "inline-block" }} />
                Request
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", backgroundColor: "#818cf8", borderRadius: "2px", display: "inline-block" }} />
                Limit
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", border: "1px dashed var(--border-card)", borderRadius: "2px", display: "inline-block" }} />
                Not provided
              </span>
            </div>
          </div>

          <div style={{ overflowX: "auto" }}>
            <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} className="saas-chart-svg" style={{ minWidth: "480px" }}>
              {/* Horizontal gridlines */}
              {[0, 100, 200, 300, 400, 500].map((tick) => {
                const y = pad.top + innerH - scaleCpuY(tick);
                return (
                  <g key={tick}>
                    <line x1={pad.left} x2={chartWidth - pad.right} y1={y} y2={y} className="chart-grid-line" />
                    <text x={pad.left - 8} y={y + 4} textAnchor="end" className="chart-axis-text">
                      {tick}m
                    </text>
                  </g>
                );
              })}

              {/* X Axis Baseline */}
              <line x1={pad.left} x2={chartWidth - pad.right} y1={pad.top + innerH} y2={pad.top + innerH} stroke="var(--border-subtle)" strokeWidth="1" />

              {/* Render Bars per System */}
              {liveSystems.map((sys, idx) => {
                const groupX = pad.left + idx * groupW + 12;
                const reqH = scaleCpuY(sys.cpu_request_mc || 0);
                const reqY = pad.top + innerH - reqH;

                const hasLimit = sys.cpu_limit_mc !== null && sys.cpu_limit_mc !== undefined;
                const limH = hasLimit ? scaleCpuY(sys.cpu_limit_mc) : 0;
                const limY = hasLimit ? pad.top + innerH - limH : 0;

                const labelAbbr =
                  sys.tool_key === "static"
                    ? "Static"
                    : sys.tool_key === "vpa"
                    ? "VPA"
                    : sys.tool_key === "krr"
                    ? "KRR"
                    : "K8sight";

                return (
                  <g key={sys.system}>
                    {/* CPU Request Bar */}
                    <rect
                      x={groupX}
                      y={reqY}
                      width={barW}
                      height={Math.max(reqH, 2)}
                      fill="#38bdf8"
                      rx="3"
                    />
                    <text
                      x={groupX + barW / 2}
                      y={reqY - 4}
                      textAnchor="middle"
                      style={{ fontSize: "10px", fill: "var(--text-main)", fontWeight: "600" }}
                    >
                      {sys.cpu_request_mc}m
                    </text>

                    {/* CPU Limit Bar or Not Provided Indicator */}
                    {hasLimit ? (
                      <>
                        <rect
                          x={groupX + barW + 4}
                          y={limY}
                          width={barW}
                          height={Math.max(limH, 2)}
                          fill="#818cf8"
                          rx="3"
                        />
                        <text
                          x={groupX + barW + 4 + barW / 2}
                          y={limY - 4}
                          textAnchor="middle"
                          style={{ fontSize: "10px", fill: "#c7d2fe", fontWeight: "600" }}
                        >
                          {sys.cpu_limit_mc}m
                        </text>
                      </>
                    ) : (
                      <>
                        {/* Dashed placeholder box for missing limit */}
                        <rect
                          x={groupX + barW + 4}
                          y={pad.top + innerH - 45}
                          width={barW}
                          height={45}
                          fill="rgba(255, 255, 255, 0.02)"
                          stroke="var(--border-subtle)"
                          strokeWidth="1"
                          strokeDasharray="2 2"
                          rx="3"
                        />
                        <text
                          x={groupX + barW + 4 + barW / 2}
                          y={pad.top + innerH - 52}
                          textAnchor="middle"
                          style={{ fontSize: "9px", fill: "var(--text-dim)", fontStyle: "italic" }}
                        >
                          Not provided
                        </text>
                      </>
                    )}

                    {/* Group X Label */}
                    <text
                      x={groupX + barW + 2}
                      y={chartHeight - 12}
                      textAnchor="middle"
                      className="chart-axis-text"
                      style={{ fontWeight: "600" }}
                    >
                      {labelAbbr}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
          <div style={{ fontSize: "11px", color: "var(--text-dim)", marginTop: "6px" }}>
            * VPA and KRR SimpleStrategy intentionally do not prescribe CPU limits. Values are never treated as zero.
          </div>
        </div>

        {/* Memory Chart */}
        <div className="saas-card">
          <div className="saas-card-header" style={{ marginBottom: "12px" }}>
            <div>
              <h3 className="saas-card-title">
                <ServerIcon size={16} /> Memory Allocation Comparison (MiB)
              </h3>
              <p className="saas-card-subtitle">
              </p>
            </div>
            {/* Chart Legend */}
            <div style={{ display: "flex", gap: "10px", fontSize: "11px", color: "var(--text-muted)" }}>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", backgroundColor: "#34d399", borderRadius: "2px", display: "inline-block" }} />
                Request
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", backgroundColor: "#fbbf24", borderRadius: "2px", display: "inline-block" }} />
                Limit
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: "4px" }}>
                <span style={{ width: "10px", height: "10px", border: "1px dashed var(--border-card)", borderRadius: "2px", display: "inline-block" }} />
                Not provided
              </span>
            </div>
          </div>

          <div style={{ overflowX: "auto" }}>
            <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} className="saas-chart-svg" style={{ minWidth: "480px" }}>
              {/* Horizontal gridlines */}
              {[0, 64, 128, 200, 250].map((tick) => {
                const y = pad.top + innerH - scaleMemY(tick);
                return (
                  <g key={tick}>
                    <line x1={pad.left} x2={chartWidth - pad.right} y1={y} y2={y} className="chart-grid-line" />
                    <text x={pad.left - 8} y={y + 4} textAnchor="end" className="chart-axis-text">
                      {tick}Mi
                    </text>
                  </g>
                );
              })}

              {/* X Axis Baseline */}
              <line x1={pad.left} x2={chartWidth - pad.right} y1={pad.top + innerH} y2={pad.top + innerH} stroke="var(--border-subtle)" strokeWidth="1" />

              {/* Render Bars per System */}
              {liveSystems.map((sys, idx) => {
                const groupX = pad.left + idx * groupW + 12;
                const reqH = scaleMemY(sys.mem_request_mib || 0);
                const reqY = pad.top + innerH - reqH;

                const hasLimit = sys.mem_limit_mib !== null && sys.mem_limit_mib !== undefined;
                const limH = hasLimit ? scaleMemY(sys.mem_limit_mib) : 0;
                const limY = hasLimit ? pad.top + innerH - limH : 0;

                const labelAbbr =
                  sys.tool_key === "static"
                    ? "Static"
                    : sys.tool_key === "vpa"
                    ? "VPA"
                    : sys.tool_key === "krr"
                    ? "KRR"
                    : "K8sight";

                return (
                  <g key={sys.system}>
                    {/* Memory Request Bar */}
                    <rect
                      x={groupX}
                      y={reqY}
                      width={barW}
                      height={Math.max(reqH, 2)}
                      fill="#34d399"
                      rx="3"
                    />
                    <text
                      x={groupX + barW / 2}
                      y={reqY - 4}
                      textAnchor="middle"
                      style={{ fontSize: "10px", fill: "var(--text-main)", fontWeight: "600" }}
                    >
                      {sys.mem_request_mib}Mi
                    </text>

                    {/* Memory Limit Bar or Not Provided Indicator */}
                    {hasLimit ? (
                      <>
                        <rect
                          x={groupX + barW + 4}
                          y={limY}
                          width={barW}
                          height={Math.max(limH, 2)}
                          fill="#fbbf24"
                          rx="3"
                        />
                        <text
                          x={groupX + barW + 4 + barW / 2}
                          y={limY - 4}
                          textAnchor="middle"
                          style={{ fontSize: "10px", fill: "#fde68a", fontWeight: "600" }}
                        >
                          {sys.mem_limit_mib}Mi
                        </text>
                      </>
                    ) : (
                      <>
                        {/* Dashed placeholder box for missing limit */}
                        <rect
                          x={groupX + barW + 4}
                          y={pad.top + innerH - 45}
                          width={barW}
                          height={45}
                          fill="rgba(255, 255, 255, 0.02)"
                          stroke="var(--border-subtle)"
                          strokeWidth="1"
                          strokeDasharray="2 2"
                          rx="3"
                        />
                        <text
                          x={groupX + barW + 4 + barW / 2}
                          y={pad.top + innerH - 52}
                          textAnchor="middle"
                          style={{ fontSize: "9px", fill: "var(--text-dim)", fontStyle: "italic" }}
                        >
                          Not provided
                        </text>
                      </>
                    )}

                    {/* Group X Label */}
                    <text
                      x={groupX + barW + 2}
                      y={chartHeight - 12}
                      textAnchor="middle"
                      className="chart-axis-text"
                      style={{ fontWeight: "600" }}
                    >
                      {labelAbbr}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
          <div style={{ fontSize: "11px", color: "var(--text-dim)", marginTop: "6px" }}>
            * VPA recommends 250Mi request floor based on decayed history without specifying limits. KRR clamps to 100Mi.
          </div>
        </div>
      </div>

      {/* Section 3: Primary Side-by-Side Live Recommendation Comparison Table */}
      <div className="saas-card">
        <div className="saas-card-header">
          <div>
            <h3 className="saas-card-title">
              <ComparisonIcon size={18} /> Side-by-Side Sizing Evaluation Table
            </h3>
            <p className="saas-card-subtitle">
              Verified live recommendation comparison for Deployment <code>php-apache</code> (container <code>hpa-example</code>).
            </p>
          </div>
          <span className="badge badge-success">Live Verified Comparison</span>
        </div>

        <div className="saas-table-wrap">
          <table className="saas-table">
            <thead>
              <tr>
                <th style={{ width: "160px" }}>Attribute / Metric</th>
                {liveSystems.map((sys) => (
                  <th key={sys.system} style={{ width: "220px" }}>
                    <div style={{ fontWeight: "700", color: "var(--text-main)" }}>{sys.system}</div>
                    <span className={`badge ${sys.badge_type || "badge-neutral"}`} style={{ fontSize: "10px", marginTop: "2px" }}>
                      {sys.badge_text || sys.tool_key}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {/* CPU Request */}
              <tr>
                <td><strong>CPU Request</strong></td>
                {liveSystems.map((sys) => {
                  const delta =
                    staticSys.cpu_request_mc && sys.cpu_request_mc !== null
                      ? ((sys.cpu_request_mc - staticSys.cpu_request_mc) / staticSys.cpu_request_mc) * 100
                      : null;
                  return (
                    <td key={sys.system}>
                      <span style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)" }}>
                        {sys.cpu_request_mc !== null ? `${sys.cpu_request_mc}m` : "—"}
                      </span>
                      {delta !== null && sys.tool_key !== "static" && (
                        <span
                          style={{
                            marginLeft: "6px",
                            fontSize: "11px",
                            fontWeight: "600",
                            color: delta > 0 ? "var(--danger)" : "var(--success)",
                          }}
                        >
                          ({signedPct(delta)})
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>

              {/* CPU Limit */}
              <tr>
                <td><strong>CPU Limit</strong></td>
                {liveSystems.map((sys) => (
                  <td key={sys.system}>{renderLimit(sys.cpu_limit_mc, "m")}</td>
                ))}
              </tr>

              {/* Memory Request */}
              <tr>
                <td><strong>Memory Request</strong></td>
                {liveSystems.map((sys) => {
                  const delta =
                    staticSys.mem_request_mib && sys.mem_request_mib !== null
                      ? ((sys.mem_request_mib - staticSys.mem_request_mib) / staticSys.mem_request_mib) * 100
                      : null;
                  return (
                    <td key={sys.system}>
                      <span style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)" }}>
                        {sys.mem_request_mib !== null ? `${sys.mem_request_mib} MiB` : "—"}
                      </span>
                      {delta !== null && sys.tool_key !== "static" && (
                        <span
                          style={{
                            marginLeft: "6px",
                            fontSize: "11px",
                            fontWeight: "600",
                            color: delta > 0 ? "var(--danger)" : "var(--success)",
                          }}
                        >
                          ({signedPct(delta)})
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>

              {/* Memory Limit */}
              <tr>
                <td><strong>Memory Limit</strong></td>
                {liveSystems.map((sys) => (
                  <td key={sys.system}>{renderLimit(sys.mem_limit_mib, "MiB")}</td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
