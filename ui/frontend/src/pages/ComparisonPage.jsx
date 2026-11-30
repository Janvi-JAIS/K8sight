import React, { useEffect, useState, useCallback, useMemo } from "react";
import { useWorkload } from "../context/WorkloadContext";
import { api } from "../services/api";
import {
  ComparisonIcon,
  ShieldAlertIcon,
  CpuIcon,
  ServerIcon,
  RefreshIcon,
} from "../components/Icons";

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
      available: true,
      evaluation_mode: "Deployed reference specification",
      source: "Deployment manifest (spec.template.spec.containers[0].resources)",
      cpu_request_mc: 200,
      cpu_limit_mc: 500,
      mem_request_mib: 64,
      mem_limit_mib: 128,
      limitations: "Fixed reference deployment configuration (200m/500m, 64Mi/128Mi).",
    },
    {
      system: "Kubernetes VPA",
      tool_key: "vpa",
      badge_type: "badge-neutral",
      badge_text: "In-Cluster Autoscaler",
      available: true,
      evaluation_mode: "In-cluster recommendation (updateMode: Off)",
      source: "CustomResourceDefinition php-apache-vpa (.status.recommendation)",
      cpu_request_mc: 25,
      cpu_limit_mc: null,
      mem_request_mib: 250,
      mem_limit_mib: null,
      limitations: "Update mode Off; minimum floor clamps CPU request to 25m and quadruples memory request to 250Mi minimum floor.",
    },
    {
      system: "Robusta KRR",
      tool_key: "krr",
      badge_type: "badge-warning",
      badge_text: "Offline Scan (Stale)",
      available: true,
      freshness_status: "stale",
      source_report: "krr-live-scan-20261027T105759Z.json",
      report_age_human: "13 days ago",
      evaluation_mode: "Offline container scan report (SimpleStrategy)",
      source: "Offline Robusta KRR scan report (krr-live-scan-20261027T105759Z.json)",
      cpu_request_mc: 10,
      cpu_limit_mc: null,
      mem_request_mib: 100,
      mem_limit_mib: 100,
      limitations: "SimpleStrategy; CPU request (10m) and memory request (100Mi) hit minimum floors. CPU limit not provided.",
    },
    {
      system: "K8sight",
      tool_key: "k8sight",
      badge_type: "badge-primary",
      badge_text: "Live ML Pipeline",
      available: true,
      evaluation_mode: "Live pipeline (10m window, 15s step, ML classification & 60s forecaster)",
      source: "Live classification & 60s forecaster (Random Forest V2 Workload Classifier)",
      cpu_request_mc: 10,
      cpu_limit_mc: 20,
      mem_request_mib: 16,
      mem_limit_mib: 16,
      limitations: "Live ML pipeline with conservative envelope.",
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

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);

  const fetchComparison = useCallback(() => {
    // Rule 3: Until a container is selected for multi-container workloads, do not call APIs
    if (isContainerSelectionRequired) {
      setData(null);
      setError(null);
      setLoading(false);
      setRefreshing(false);
      return;
    }

    setRefreshing(true);
    setLoading(true);

    // If reference workload with default container, parameterless call preserves historical Stage 1 experience
    const promise =
      isReferenceWorkload && !selectedContainer
        ? api.rightSizingBaselines()
        : api.rightSizingBaselines(selectedNamespace, selectedDeploymentName, selectedContainer);

    promise
      .then((res) => {
        if (res?.available === false && !res.per_container_comparison) {
          setError(res.reason || "Baseline comparisons unavailable for this workload");
          setData(res);
        } else {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        setError(err.message || "Failed to fetch baseline comparisons");
        setData(null);
      })
      .finally(() => {
        setLoading(false);
        setRefreshing(false);
      });
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, isContainerSelectionRequired, isReferenceWorkload]);

  // Immediately clear old comparison data on selection change and fetch fresh
  useEffect(() => {
    setData(null);
    setError(null);
    fetchComparison();
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, fetchComparison]);

  const activeContainerName = selectedContainer || (availableContainers.length === 1 ? availableContainers[0] : null);

  // Derive systems array from workload comparison or historical payload
  const liveSystems = useMemo(() => {
    let raw = [];
    if (data?.per_container_comparison?.systems) {
      raw = data.per_container_comparison.systems;
    } else if (data?.verified_live_comparison?.systems) {
      raw = data.verified_live_comparison.systems;
    } else if (isReferenceWorkload) {
      raw = DEFAULT_VERIFIED_COMPARISON.systems;
    }
    return raw.map((sys) => ({
      ...sys,
      system: sys.system || sys.tool_name || sys.tool_key || "Unknown",
    }));
  }, [data, isReferenceWorkload]);

  const staticSys = liveSystems.find((s) => s.tool_key === "static") || liveSystems[0] || {};
  const hasStaticCpuReq = staticSys.cpu_request_mc != null;
  const hasStaticMemReq = staticSys.mem_request_mib != null;

  const totalAlloc = data?.total_deployment_allocation;
  const historicalBenchmarks = data?.historical_comparisons || data?.comparisons || [];

  // SVG Chart Configuration
  const chartWidth = 520;
  const chartHeight = 220;
  const pad = { top: 30, right: 25, bottom: 45, left: 55 };
  const innerW = chartWidth - pad.left - pad.right;
  const innerH = chartHeight - pad.top - pad.bottom;
  const groupCount = Math.max(1, liveSystems.length);
  const groupW = innerW / groupCount;
  const barW = Math.min(22, (groupW - 20) / 2);

  // Dynamic Chart Scales based on available valid numbers (never convert missing to 0 or arbitrary scale)
  const availableCpuVals = liveSystems
    .filter((s) => s.available !== false)
    .flatMap((s) => [s.cpu_request_mc, s.cpu_limit_mc])
    .filter((v) => v != null && Number.isFinite(v));
  const maxCpuVal = availableCpuVals.length ? Math.max(...availableCpuVals) : 200;
  const maxCpuY = Math.max(50, Math.ceil((maxCpuVal * 1.25) / 50) * 50);
  const scaleCpuY = (val) => (val !== null && val !== undefined && Number.isFinite(val) ? (val / maxCpuY) * innerH : 0);

  const availableMemVals = liveSystems
    .filter((s) => s.available !== false)
    .flatMap((s) => [s.mem_request_mib, s.mem_limit_mib])
    .filter((v) => v != null && Number.isFinite(v));
  const maxMemVal = availableMemVals.length ? Math.max(...availableMemVals) : 150;
  const maxMemY = Math.max(50, Math.ceil((maxMemVal * 1.25) / 50) * 50);
  const scaleMemY = (val) => (val !== null && val !== undefined && Number.isFinite(val) ? (val / maxMemY) * innerH : 0);

  return (
    <div className="comparison-page">
      {/* Page Header */}
      <div style={{ marginBottom: "20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: "12px" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`}>
                {isReferenceWorkload ? "Reference Workload" : "Candidate Workload"}
              </span>
              {!isReferenceWorkload && (
                <span
                  className="badge badge-warning"
                  title="Cross-workload inference: model was trained on PHP-Apache reference telemetry and is experimental on this workload."
                >
                  Experimental ML
                </span>
              )}
              <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                Workload Recommendation Comparison
              </h2>
            </div>
            <p style={{ fontSize: "13px", color: "var(--text-muted)", margin: "4px 0 0 0" }}>
              Side-by-side evaluation for Deployment <strong>{selectedDeploymentName || "php-apache"}</strong> (container <code>{activeContainerName || "(selection required)"}</code>, namespace <code>{selectedNamespace}</code>).
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={fetchComparison}
              disabled={refreshing || isContainerSelectionRequired}
            >
              <RefreshIcon size={14} spinning={refreshing} />
              <span>{refreshing ? "Refreshing..." : "Refresh Comparison"}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Inline Container Selector (Rule 7: Show only when multiple containers exist) */}
      {isMultiContainer && (
        <div style={{ display: "flex", alignItems: "center", gap: "10px", margin: "0 0 18px 0", padding: "10px 14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)", border: "1px solid var(--border-subtle)", flexWrap: "wrap" }}>
          <span style={{ fontSize: "12px", fontWeight: "600", color: "var(--text-main)" }}>Select Container:</span>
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

      {isContainerSelectionRequired ? (
        <div className="saas-card" style={{ padding: "36px", textAlign: "center", color: "var(--text-muted)" }}>
          <ServerIcon size={24} style={{ margin: "0 auto 8px auto", display: "block", color: "var(--warning)" }} />
          <h4 style={{ color: "var(--text-main)", marginBottom: "6px" }}>Container Selection Required</h4>
          <p style={{ fontSize: "13px", maxWidth: "520px", margin: "0 auto" }}>
            Deployment <strong>{selectedDeploymentName}</strong> contains {availableContainers.length} containers ({availableContainers.join(", ")}).
            Select a container above to generate multi-system baseline comparisons.
          </p>
        </div>
      ) : error ? (
        <div className="saas-alert saas-alert-danger" style={{ marginBottom: "20px" }}>
          <ShieldAlertIcon size={18} />
          <div>{error}</div>
        </div>
      ) : loading && !data ? (
        <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
          Loading multi-system comparison for {selectedDeploymentName}...
        </div>
      ) : (
        <>
          {/* Section 1: Side-by-Side Sizing Overview Cards (Grid of 4) */}
          <div className="grid-cols-4" style={{ marginBottom: "24px" }}>
            {liveSystems.map((sys) => {
              const isAvail = sys.available !== false;
              const isKrr = sys.tool_key === "krr";
              const isVpa = sys.tool_key === "vpa";
              const isStatic = sys.tool_key === "static";

              // Never calculate deltas from missing or unavailable values
              const cpuReqDelta =
                isAvail && hasStaticCpuReq && sys.cpu_request_mc != null
                  ? ((sys.cpu_request_mc - staticSys.cpu_request_mc) / staticSys.cpu_request_mc) * 100
                  : null;
              const memReqDelta =
                isAvail && hasStaticMemReq && sys.mem_request_mib != null
                  ? ((sys.mem_request_mib - staticSys.mem_request_mib) / staticSys.mem_request_mib) * 100
                  : null;

              // Freshness badge for KRR
              let krrBadgeClass = "badge-neutral";
              let krrBadgeText = sys.badge_text || "Offline Scan Report";
              const isNodeKrrFallback =
                isKrr &&
                !isReferenceWorkload &&
                (sys.warnings?.includes("NoPrometheusPods") ||
                  sys.source_report?.includes("krr-live-scan-validation"));

              if (isKrr && isAvail) {
                if (isNodeKrrFallback) {
                  krrBadgeClass = "badge-warning";
                  krrBadgeText = "Minimum-Floor Fallback";
                } else if (sys.freshness_status === "current") {
                  krrBadgeClass = "badge-success";
                } else if (sys.freshness_status === "aging") {
                  krrBadgeClass = "badge-warning";
                } else if (sys.freshness_status === "stale") {
                  krrBadgeClass = "badge-neutral";
                }
                if (!isNodeKrrFallback) {
                  krrBadgeText = sys.freshness_status === "stale" ? "Offline Scan (Stale)" : sys.badge_text || "Offline Scan Report";
                }
              }

              return (
                <div key={sys.system} className="saas-card" style={{ display: "flex", flexDirection: "column" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "8px", gap: "6px" }}>
                    <h4 style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                      {sys.system}
                    </h4>
                    <span
                      className={`badge ${!isAvail ? "badge-danger" : isKrr ? krrBadgeClass : sys.badge_type || "badge-neutral"}`}
                      style={{ fontSize: "10px", whiteSpace: "nowrap" }}
                    >
                      {!isAvail ? "Unavailable" : isKrr ? krrBadgeText : sys.badge_text || sys.tool_key}
                    </span>
                  </div>

                  {/* KRR Provenance & Freshness Subtitle */}
                  {isKrr && (
                    <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "8px" }}>
                      {isAvail ? (
                        <span>
                          Scan: <strong>{sys.report_age_human || "archived"}</strong> ({sys.source_report || "scan report"})
                        </span>
                      ) : (
                        <span style={{ color: "var(--text-dim)" }}>No matching report found</span>
                      )}
                    </div>
                  )}

                  {/* KRR Node Fallback Explanation */}
                  {isKrr && isNodeKrrFallback && (
                    <div
                      style={{
                        fontSize: "11px",
                        lineHeight: "1.45",
                        color: "var(--warning)",
                        background: "rgba(234, 179, 8, 0.08)",
                        padding: "8px 10px",
                        borderRadius: "6px",
                        border: "1px solid var(--warning-border)",
                        marginBottom: "10px",
                      }}
                    >
                      KRR scanned validation/node-app:node-server using SimpleStrategy, but Prometheus pod discovery failed (NoPrometheusPods). The displayed 10m CPU and 100Mi memory values are configured minimum fallback values, not workload-derived recommendations.
                    </div>
                  )}

                  {/* VPA Target Notice */}
                  {isVpa && isAvail && sys.vpa_name && (
                    <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "8px" }}>
                      CRD: <strong>{sys.vpa_name}</strong> (mode: {sys.update_mode || "Off"})
                    </div>
                  )}

                  {/* Resource Summary Pill */}
                  <div
                    style={{
                      padding: "10px",
                      borderRadius: "6px",
                      backgroundColor: "rgba(255, 255, 255, 0.03)",
                      border: "1px solid var(--border-subtle)",
                      marginBottom: "12px",
                      fontSize: "12px",
                      flex: 1,
                    }}
                  >
                    {!isAvail ? (
                      <div style={{ color: "var(--text-dim)", fontStyle: "italic", lineHeight: "1.4" }}>
                        {sys.reason || "Recommendation unavailable for this workload."}
                      </div>
                    ) : (
                      <>
                        {sys.reduction_advisory_only ? (
                          <div>
                            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "4px" }}>
                              <span style={{ color: "var(--text-muted)" }}>Operational Action:</span>
                              <strong style={{ color: "var(--warning)" }}>Keep current allocation</strong>
                            </div>
                            <div style={{ fontSize: "11px", color: "var(--text-main)", marginBottom: "2px" }}>
                              <span style={{ color: "var(--text-muted)" }}>Approved CPU: </span>
                              <strong>{staticSys?.cpu_request_mc != null ? `${staticSys.cpu_request_mc}m` : "100m"}</strong> req / <strong>{staticSys?.cpu_limit_mc != null ? `${staticSys.cpu_limit_mc}m` : "200m"}</strong> limit
                            </div>
                            <div style={{ fontSize: "11px", color: "var(--text-main)", marginBottom: "6px" }}>
                              <span style={{ color: "var(--text-muted)" }}>Approved Memory: </span>
                              <strong>{staticSys?.mem_request_mib != null ? `${staticSys.mem_request_mib}Mi` : "64Mi"}</strong> req / <strong>{staticSys?.mem_limit_mib != null ? `${staticSys.mem_limit_mib}Mi` : "128Mi"}</strong> limit
                            </div>
                            <div style={{ fontSize: "11px", color: "var(--text-dim)", background: "rgba(234, 179, 8, 0.08)", padding: "4px 8px", borderRadius: "4px", border: "1px solid var(--warning-border)", marginTop: "4px" }}>
                              Candidate (advisory only; not applied): {sys.cpu_request_mc != null ? `${sys.cpu_request_mc}m` : "—"} req / {sys.cpu_limit_mc != null ? `${sys.cpu_limit_mc}m` : "—"} lim CPU, {sys.mem_request_mib != null ? `${sys.mem_request_mib}Mi` : "—"} req / {sys.mem_limit_mib != null ? `${sys.mem_limit_mib}Mi` : "—"} lim Mem
                            </div>
                          </div>
                        ) : (
                          <>
                            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "6px" }}>
                              <span style={{ color: "var(--text-muted)" }}>CPU Req / Lim:</span>
                              <span style={{ fontWeight: "600", color: "var(--text-main)" }}>
                                {sys.cpu_request_mc != null ? `${sys.cpu_request_mc}m` : <em style={{ color: "var(--text-dim)" }}>Unset</em>} /{" "}
                                {sys.cpu_limit_mc != null ? `${sys.cpu_limit_mc}m` : <em style={{ color: "var(--text-dim)" }}>Not provided</em>}
                              </span>
                            </div>
                            <div style={{ display: "flex", justifyContent: "space-between" }}>
                              <span style={{ color: "var(--text-muted)" }}>Mem Req / Lim:</span>
                              <span style={{ fontWeight: "600", color: "var(--text-main)" }}>
                                {sys.mem_request_mib != null ? `${sys.mem_request_mib}Mi` : <em style={{ color: "var(--text-dim)" }}>Unset</em>} /{" "}
                                {sys.mem_limit_mib != null ? `${sys.mem_limit_mib}Mi` : <em style={{ color: "var(--text-dim)" }}>Not provided</em>}
                              </span>
                            </div>
                          </>
                        )}
                      </>
                    )}
                  </div>

                  {/* Percentage Change / Delta Badges */}
                  <div style={{ display: "flex", gap: "6px", fontSize: "11px", flexWrap: "wrap" }}>
                    {!isAvail ? (
                      <span className="badge badge-neutral" style={{ fontSize: "10px", color: "var(--text-dim)" }}>
                        No Recommendations
                      </span>
                    ) : isStatic ? (
                      <span className="badge badge-neutral" style={{ fontSize: "10px" }}>
                        {hasStaticCpuReq ? "Deployed Manifest" : "Manifest Unset"}
                      </span>
                    ) : !hasStaticCpuReq && !hasStaticMemReq ? (
                      <span className="badge badge-neutral" style={{ fontSize: "10px" }}>
                        No Baseline Limits
                      </span>
                    ) : sys.reduction_advisory_only ? (
                      <span
                        className="badge badge-warning"
                        style={{ fontSize: "10px", padding: "2px 6px" }}
                      >
                        Candidate Advisory Only (Not Applied)
                      </span>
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

          {/* Total Deployment Allocation Card (Separate from per-container sizing) */}
          {totalAlloc?.desired_replicas > 1 && totalAlloc?.total_k8sight_deployment_requests?.cpu_request_mc != null && (
            <div className="saas-card" style={{ marginBottom: "24px", background: "var(--bg-subtle)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px", flexWrap: "wrap", gap: "8px" }}>
                <div>
                  <h4 style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                    Total Deployment Allocation ({totalAlloc.desired_replicas} Replicas)
                  </h4>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    Deployment aggregate across all pod replicas sharing the recommended container Pod specification.
                  </span>
                </div>
                <span className="badge badge-primary">Scope: Deployment Aggregate</span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "10px", marginTop: "10px" }}>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total CPU Request</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {totalAlloc.total_k8sight_deployment_requests.cpu_request_mc}m
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total CPU Limit</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {totalAlloc.total_k8sight_deployment_limits?.cpu_limit_mc != null ? `${totalAlloc.total_k8sight_deployment_limits.cpu_limit_mc}m` : "Not provided"}
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total Mem Request</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {totalAlloc.total_k8sight_deployment_requests.memory_request_mib} MiB
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total Mem Limit</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {totalAlloc.total_k8sight_deployment_limits?.memory_limit_mib != null ? `${totalAlloc.total_k8sight_deployment_limits.memory_limit_mib} MiB` : "Not provided"}
                  </strong>
                </div>
              </div>
            </div>
          )}

          {/* Section 2: Side-by-Side Resource Allocation Visual Charts */}
          <div className="grid-cols-2" style={{ marginBottom: "24px" }}>
            {/* CPU Chart */}
            <div className="saas-card">
              <div className="saas-card-header" style={{ marginBottom: "12px" }}>
                <div>
                  <h3 className="saas-card-title">
                    <CpuIcon size={16} /> Per-Container CPU Allocation (millicores)
                  </h3>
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
                    Unavailable / Unset
                  </span>
                </div>
              </div>

              <div style={{ overflowX: "auto" }}>
                <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} className="saas-chart-svg" style={{ minWidth: "480px" }}>
                  {/* Horizontal gridlines */}
                  {[0, 0.25, 0.5, 0.75, 1.0].map((fraction) => {
                    const tickVal = Math.round(maxCpuY * fraction);
                    const y = pad.top + innerH - fraction * innerH;
                    return (
                      <g key={tickVal}>
                        <line x1={pad.left} x2={chartWidth - pad.right} y1={y} y2={y} className="chart-grid-line" />
                        <text x={pad.left - 8} y={y + 4} textAnchor="end" className="chart-axis-text">
                          {tickVal}m
                        </text>
                      </g>
                    );
                  })}

                  <line x1={pad.left} x2={chartWidth - pad.right} y1={pad.top + innerH} y2={pad.top + innerH} stroke="var(--border-subtle)" strokeWidth="1" />

                  {/* Render Bars per System (Never calculate bars from missing values or convert unavailable to 0) */}
                  {liveSystems.map((sys, idx) => {
                    const groupX = pad.left + idx * groupW + 12;
                    const isAvail = sys.available !== false;
                    const hasReq = isAvail && sys.cpu_request_mc != null;
                    const hasLimit = isAvail && sys.cpu_limit_mc != null;

                    const reqH = hasReq ? scaleCpuY(sys.cpu_request_mc) : 0;
                    const reqY = pad.top + innerH - reqH;
                    const limH = hasLimit ? scaleCpuY(sys.cpu_limit_mc) : 0;
                    const limY = pad.top + innerH - limH;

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
                        {!isAvail ? (
                          <>
                            {/* Clear dashed placeholder box for unavailable systems */}
                            <rect
                              x={groupX}
                              y={pad.top + innerH - 45}
                              width={barW * 2 + 4}
                              height={45}
                              fill="rgba(239, 68, 68, 0.04)"
                              stroke="var(--border-subtle)"
                              strokeWidth="1"
                              strokeDasharray="3 3"
                              rx="3"
                            />
                            <text
                              x={groupX + barW + 2}
                              y={pad.top + innerH - 22}
                              textAnchor="middle"
                              style={{ fontSize: "10px", fill: "var(--text-dim)", fontStyle: "italic" }}
                            >
                              Unavailable
                            </text>
                          </>
                        ) : (
                          <>
                            {/* CPU Request Bar */}
                            {hasReq ? (
                              <>
                                <rect
                                  x={groupX}
                                  y={reqY}
                                  width={barW}
                                  height={Math.max(reqH, 3)}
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
                              </>
                            ) : (
                              <rect
                                x={groupX}
                                y={pad.top + innerH - 35}
                                width={barW}
                                height={35}
                                fill="rgba(255, 255, 255, 0.02)"
                                stroke="var(--border-subtle)"
                                strokeWidth="1"
                                strokeDasharray="2 2"
                                rx="3"
                              />
                            )}

                            {/* CPU Limit Bar or Not Provided Indicator */}
                            {hasLimit ? (
                              <>
                                <rect
                                  x={groupX + barW + 4}
                                  y={limY}
                                  width={barW}
                                  height={Math.max(limH, 3)}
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
                                <rect
                                  x={groupX + barW + 4}
                                  y={pad.top + innerH - 35}
                                  width={barW}
                                  height={35}
                                  fill="rgba(255, 255, 255, 0.02)"
                                  stroke="var(--border-subtle)"
                                  strokeWidth="1"
                                  strokeDasharray="2 2"
                                  rx="3"
                                />
                                <text
                                  x={groupX + barW + 4 + barW / 2}
                                  y={pad.top + innerH - 14}
                                  textAnchor="middle"
                                  style={{ fontSize: "9px", fill: "var(--text-dim)", fontStyle: "italic" }}
                                >
                                  Unset
                                </text>
                              </>
                            )}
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
                * VPA and Robusta KRR SimpleStrategy intentionally do not prescribe CPU limits.
              </div>
            </div>

            {/* Memory Chart */}
            <div className="saas-card">
              <div className="saas-card-header" style={{ marginBottom: "12px" }}>
                <div>
                  <h3 className="saas-card-title">
                    <ServerIcon size={16} /> Per-Container Memory Allocation (MiB)
                  </h3>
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
                    Unavailable / Unset
                  </span>
                </div>
              </div>

              <div style={{ overflowX: "auto" }}>
                <svg viewBox={`0 0 ${chartWidth} ${chartHeight}`} className="saas-chart-svg" style={{ minWidth: "480px" }}>
                  {/* Horizontal gridlines */}
                  {[0, 0.25, 0.5, 0.75, 1.0].map((fraction) => {
                    const tickVal = Math.round(maxMemY * fraction);
                    const y = pad.top + innerH - fraction * innerH;
                    return (
                      <g key={tickVal}>
                        <line x1={pad.left} x2={chartWidth - pad.right} y1={y} y2={y} className="chart-grid-line" />
                        <text x={pad.left - 8} y={y + 4} textAnchor="end" className="chart-axis-text">
                          {tickVal}Mi
                        </text>
                      </g>
                    );
                  })}

                  <line x1={pad.left} x2={chartWidth - pad.right} y1={pad.top + innerH} y2={pad.top + innerH} stroke="var(--border-subtle)" strokeWidth="1" />

                  {/* Render Bars per System */}
                  {liveSystems.map((sys, idx) => {
                    const groupX = pad.left + idx * groupW + 12;
                    const isAvail = sys.available !== false;
                    const hasReq = isAvail && sys.mem_request_mib != null;
                    const hasLimit = isAvail && sys.mem_limit_mib != null;

                    const reqH = hasReq ? scaleMemY(sys.mem_request_mib) : 0;
                    const reqY = pad.top + innerH - reqH;
                    const limH = hasLimit ? scaleMemY(sys.mem_limit_mib) : 0;
                    const limY = pad.top + innerH - limH;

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
                        {!isAvail ? (
                          <>
                            <rect
                              x={groupX}
                              y={pad.top + innerH - 45}
                              width={barW * 2 + 4}
                              height={45}
                              fill="rgba(239, 68, 68, 0.04)"
                              stroke="var(--border-subtle)"
                              strokeWidth="1"
                              strokeDasharray="3 3"
                              rx="3"
                            />
                            <text
                              x={groupX + barW + 2}
                              y={pad.top + innerH - 22}
                              textAnchor="middle"
                              style={{ fontSize: "10px", fill: "var(--text-dim)", fontStyle: "italic" }}
                            >
                              Unavailable
                            </text>
                          </>
                        ) : (
                          <>
                            {/* Memory Request Bar */}
                            {hasReq ? (
                              <>
                                <rect
                                  x={groupX}
                                  y={reqY}
                                  width={barW}
                                  height={Math.max(reqH, 3)}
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
                              </>
                            ) : (
                              <rect
                                x={groupX}
                                y={pad.top + innerH - 35}
                                width={barW}
                                height={35}
                                fill="rgba(255, 255, 255, 0.02)"
                                stroke="var(--border-subtle)"
                                strokeWidth="1"
                                strokeDasharray="2 2"
                                rx="3"
                              />
                            )}

                            {/* Memory Limit Bar */}
                            {hasLimit ? (
                              <>
                                <rect
                                  x={groupX + barW + 4}
                                  y={limY}
                                  width={barW}
                                  height={Math.max(limH, 3)}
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
                                <rect
                                  x={groupX + barW + 4}
                                  y={pad.top + innerH - 35}
                                  width={barW}
                                  height={35}
                                  fill="rgba(255, 255, 255, 0.02)"
                                  stroke="var(--border-subtle)"
                                  strokeWidth="1"
                                  strokeDasharray="2 2"
                                  rx="3"
                                />
                                <text
                                  x={groupX + barW + 4 + barW / 2}
                                  y={pad.top + innerH - 14}
                                  textAnchor="middle"
                                  style={{ fontSize: "9px", fill: "var(--text-dim)", fontStyle: "italic" }}
                                >
                                  Unset
                                </text>
                              </>
                            )}
                          </>
                        )}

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
                * Standard VPA omits memory limits to avoid pod evictions; KRR SimpleStrategy sets matching limit.
              </div>
            </div>
          </div>

          {/* Section 3: Primary Side-by-Side Live Recommendation Comparison Table */}
          <div className="saas-card" style={{ marginBottom: "24px" }}>
            <div className="saas-card-header">
              <div>
                <h3 className="saas-card-title">
                  <ComparisonIcon size={18} /> Side-by-Side Sizing Evaluation Table
                </h3>
                <p className="saas-card-subtitle">
                  Per-container sizing evaluation for Deployment <code>{selectedDeploymentName || "php-apache"}</code> (container <code>{activeContainerName}</code>).
                </p>
              </div>
              <span className="badge badge-success">Live Workload Comparison</span>
            </div>

            <div className="saas-table-wrap">
              <table className="saas-table">
                <thead>
                  <tr>
                    <th style={{ width: "160px" }}>Attribute / Metric</th>
                    {liveSystems.map((sys) => {
                      const isSysKrr = sys.tool_key === "krr";
                      const isSysNodeKrrFallback =
                        isSysKrr &&
                        !isReferenceWorkload &&
                        (sys.warnings?.includes("NoPrometheusPods") ||
                          sys.source_report?.includes("krr-live-scan-validation"));

                      const badgeClass =
                        sys.available === false
                          ? "badge-danger"
                          : isSysNodeKrrFallback
                          ? "badge-warning"
                          : sys.badge_type || "badge-neutral";

                      const badgeText =
                        sys.available === false
                          ? "Unavailable"
                          : isSysNodeKrrFallback
                          ? "Minimum-Floor Fallback"
                          : sys.badge_text || sys.tool_key;

                      return (
                        <th key={sys.system} style={{ width: "220px" }}>
                          <div style={{ fontWeight: "700", color: "var(--text-main)" }}>{sys.system}</div>
                          <span
                            className={`badge ${badgeClass}`}
                            style={{ fontSize: "10px", marginTop: "2px" }}
                          >
                            {badgeText}
                          </span>
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {/* CPU Request */}
                  <tr>
                    <td><strong>CPU Request</strong></td>
                    {liveSystems.map((sys) => {
                      const isAvail = sys.available !== false;
                      const delta =
                        isAvail && hasStaticCpuReq && sys.cpu_request_mc != null
                          ? ((sys.cpu_request_mc - staticSys.cpu_request_mc) / staticSys.cpu_request_mc) * 100
                          : null;
                      return (
                        <td key={sys.system}>
                          {!isAvail ? (
                            <span style={{ color: "var(--text-dim)", fontStyle: "italic", fontSize: "12px" }}>—</span>
                          ) : (
                            <>
                              <span style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)" }}>
                                {sys.cpu_request_mc != null ? `${sys.cpu_request_mc}m` : "Unset"}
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
                            </>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* CPU Limit */}
                  <tr>
                    <td><strong>CPU Limit</strong></td>
                    {liveSystems.map((sys) => (
                      <td key={sys.system}>
                        {sys.available === false ? (
                          <span style={{ color: "var(--text-dim)", fontStyle: "italic", fontSize: "12px" }}>—</span>
                        ) : (
                          renderLimit(sys.cpu_limit_mc, "m")
                        )}
                      </td>
                    ))}
                  </tr>

                  {/* Memory Request */}
                  <tr>
                    <td><strong>Memory Request</strong></td>
                    {liveSystems.map((sys) => {
                      const isAvail = sys.available !== false;
                      const delta =
                        isAvail && hasStaticMemReq && sys.mem_request_mib != null
                          ? ((sys.mem_request_mib - staticSys.mem_request_mib) / staticSys.mem_request_mib) * 100
                          : null;
                      return (
                        <td key={sys.system}>
                          {!isAvail ? (
                            <span style={{ color: "var(--text-dim)", fontStyle: "italic", fontSize: "12px" }}>—</span>
                          ) : (
                            <>
                              <span style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)" }}>
                                {sys.mem_request_mib != null ? `${sys.mem_request_mib} MiB` : "Unset"}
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
                            </>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* Memory Limit */}
                  <tr>
                    <td><strong>Memory Limit</strong></td>
                    {liveSystems.map((sys) => (
                      <td key={sys.system}>
                        {sys.available === false ? (
                          <span style={{ color: "var(--text-dim)", fontStyle: "italic", fontSize: "12px" }}>—</span>
                        ) : (
                          renderLimit(sys.mem_limit_mib, "MiB")
                        )}
                      </td>
                    ))}
                  </tr>

                  {/* Source / Provenance Note */}
                  <tr>
                    <td><strong>Source / Provenance</strong></td>
                    {liveSystems.map((sys) => {
                      const isSysKrr = sys.tool_key === "krr";
                      const isSysNodeKrrFallback =
                        isSysKrr &&
                        !isReferenceWorkload &&
                        (sys.warnings?.includes("NoPrometheusPods") ||
                          sys.source_report?.includes("krr-live-scan-validation"));

                      let displaySource = sys.source || sys.evaluation_mode || "—";
                      if (sys.available === false) {
                        displaySource = sys.reason || "Not configured";
                      } else if (typeof displaySource === "string" && displaySource.includes("live_pipeline.py")) {
                        displaySource = "Live classification & 60s forecaster (Random Forest V2 Workload Classifier)";
                      } else if (isSysNodeKrrFallback) {
                        displaySource =
                          "KRR scanned validation/node-app:node-server using SimpleStrategy, but Prometheus pod discovery failed (NoPrometheusPods). The displayed 10m CPU and 100Mi memory values are configured minimum fallback values, not workload-derived recommendations.";
                      }
                      return (
                        <td key={sys.system} style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          {displaySource}
                        </td>
                      );
                    })}
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
