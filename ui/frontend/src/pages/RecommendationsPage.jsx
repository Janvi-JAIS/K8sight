import React, { useEffect, useState, useCallback, useRef } from "react";
import { useWorkload } from "../context/WorkloadContext";
import { api } from "../services/api";
import {
  RecommendationsIcon,
  RefreshIcon,
  ShieldAlertIcon,
  CpuIcon,
  ServerIcon,
} from "../components/Icons";

function num(val, digits = 1) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

function deltaPct(curr, rec) {
  if (curr === null || curr === undefined || rec === null || rec === undefined || !curr) return null;
  const d = ((rec - curr) / curr) * 100;
  return d;
}

export default function RecommendationsPage() {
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
  const [lastRefreshed, setLastRefreshed] = useState(null);
  const requestIdRef = useRef(0);

  const fetchRecommendations = useCallback(() => {
    // Rule 3: Until a container is selected for multi-container workloads, do not call APIs
    if (isContainerSelectionRequired) {
      setData(null);
      setError(null);
      setLoading(false);
      setRefreshing(false);
      return;
    }

    const currentReqId = ++requestIdRef.current;
    setRefreshing(true);
    setLoading(true);
    api.liveIntelligence(selectedNamespace, selectedDeploymentName, selectedContainer)
      .then((res) => {
        // Discard stale responses if selection changed or newer request was made
        if (currentReqId !== requestIdRef.current) return;
        if (res?.target_workload && res.target_workload !== selectedDeploymentName) return;

        if (res?.available === false) {
          setError(res.reason || "Unable to fetch live recommendation snapshot for this workload");
          setData(res);
        } else {
          setData(res);
          setError(null);
          setLastRefreshed(new Date().toLocaleTimeString());
        }
      })
      .catch((err) => {
        if (currentReqId !== requestIdRef.current) return;
        setError(`Refresh failed: ${err.message}. Retaining previous snapshot.`);
      })
      .finally(() => {
        if (currentReqId === requestIdRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      });
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, isContainerSelectionRequired]);

  // When workload or container changes, immediately clear stale data and re-fetch
  useEffect(() => {
    setData(null);
    setError(null);
    fetchRecommendations();
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, fetchRecommendations]);

  const activeContainerName = selectedContainer || (availableContainers.length === 1 ? availableContainers[0] : null);

  // Dynamic baseline from backend response with dual key normalization (memory_request_mib & mem_request_mib)
  const baseline = {
    cpu_request_mc: data?.static_baseline?.cpu_request_mc ?? null,
    cpu_limit_mc: data?.static_baseline?.cpu_limit_mc ?? null,
    mem_request_mib:
      data?.static_baseline?.memory_request_mib ??
      data?.static_baseline?.mem_request_mib ??
      null,
    mem_limit_mib:
      data?.static_baseline?.memory_limit_mib ??
      data?.static_baseline?.mem_limit_mib ??
      null,
    configured: data?.static_baseline?.configured ?? false,
  };

  const rec = data?.recommendation?.recommended || {};
  const action = data?.recommendation?.action || "Evaluating";
  const actionReason = data?.recommendation?.action_reason || "Analyzing telemetry...";
  const isReductionAdvisory = Boolean(data?.recommendation?.reduction_advisory_only);
  const candidateAction = data?.recommendation?.candidate_action;
  const safetyWarnings = data?.recommendation?.safety_warnings || [];
  const drivers = data?.recommendation?.drivers || {};
  const totalAlloc = data?.total_deployment_allocation;

  const allocReplicas = totalAlloc?.desired_replicas ?? totalAlloc?.replicas;
  const allocCpuReq = totalAlloc?.total_k8sight_deployment_requests?.cpu_request_mc ?? totalAlloc?.total_cpu_request_mc;
  const allocCpuLim = totalAlloc?.total_k8sight_deployment_limits?.cpu_limit_mc ?? totalAlloc?.total_cpu_limit_mc;
  const allocMemReq = totalAlloc?.total_k8sight_deployment_requests?.memory_request_mib ?? totalAlloc?.total_memory_request_mib;
  const allocMemLim = totalAlloc?.total_k8sight_deployment_limits?.memory_limit_mib ?? totalAlloc?.total_memory_limit_mib;

  // Deltas against actual deployed manifest baseline
  const hasCpuReqBaseline = baseline.cpu_request_mc != null;
  const cpuReqDelta = hasCpuReqBaseline && rec.cpu_request_mc != null ? rec.cpu_request_mc - baseline.cpu_request_mc : null;
  const cpuReqPct = hasCpuReqBaseline ? deltaPct(baseline.cpu_request_mc, rec.cpu_request_mc) : null;

  const hasCpuLimBaseline = baseline.cpu_limit_mc != null;
  const cpuLimDelta = hasCpuLimBaseline && rec.cpu_limit_mc != null ? rec.cpu_limit_mc - baseline.cpu_limit_mc : null;
  const cpuLimPct = hasCpuLimBaseline ? deltaPct(baseline.cpu_limit_mc, rec.cpu_limit_mc) : null;

  const memReq = rec.memory_request_mib ?? rec.mem_request_mib;
  const hasMemReqBaseline = baseline.mem_request_mib != null;
  const memReqDelta = hasMemReqBaseline && memReq != null ? memReq - baseline.mem_request_mib : null;
  const memReqPct = hasMemReqBaseline ? deltaPct(baseline.mem_request_mib, memReq) : null;

  const memLim = rec.memory_limit_mib ?? rec.mem_limit_mib;
  const hasMemLimBaseline = baseline.mem_limit_mib != null;
  const memLimDelta = hasMemLimBaseline && memLim != null ? memLim - baseline.mem_limit_mib : null;
  const memLimPct = hasMemLimBaseline ? deltaPct(baseline.mem_limit_mib, memLim) : null;

  return (
    <div className="recommendations-page">
      {/* Page Header with Dynamic Workload Identity */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "20px", flexWrap: "wrap", gap: "12px" }}>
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
            <span
              className="badge badge-neutral"
              title="Recommendations are strictly advisory. K8sight does not automatically mutate Kubernetes deployments."
            >
              Advisory Only
            </span>
            <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
              Resource Right-Sizing Recommendations
            </h2>
          </div>
          <p style={{ fontSize: "13px", color: "var(--text-muted)", margin: "4px 0 0 0" }}>
            Evidence-based sizing advisory for <strong>{selectedDeploymentName || "php-apache"}</strong> (container <code>{activeContainerName || "(selection required)"}</code>) in namespace <code>{selectedNamespace}</code>.
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          {lastRefreshed && (
            <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
              Snapshot: <strong>{lastRefreshed}</strong>
            </span>
          )}
          <button
            type="button"
            className="btn btn-primary"
            onClick={fetchRecommendations}
            disabled={refreshing || isContainerSelectionRequired}
          >
            <RefreshIcon size={14} spinning={refreshing} />
            <span>{refreshing ? "Refreshing Snapshot..." : "Refresh Recommendations"}</span>
          </button>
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
            Select a container above to generate right-sizing recommendations.
          </p>
        </div>
      ) : error ? (
        <div className="saas-alert saas-alert-danger">
          <ShieldAlertIcon size={18} />
          <div>{error}</div>
        </div>
      ) : loading && !data ? (
        <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
          Calculating right-sizing recommendations from telemetry for {selectedDeploymentName}...
        </div>
      ) : (
        <>
          {/* Action & Policy Summary Banner */}
          <div className="saas-card" style={{ marginBottom: "24px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "14px", flexWrap: "wrap", gap: "10px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
                <span style={{ fontSize: "14px", fontWeight: "600", color: "var(--text-main)" }}>Recommended Action:</span>
                <span
                  className="badge"
                  style={{
                    fontSize: "14px",
                    padding: "4px 12px",
                    fontWeight: "700",
                    background: action === "Increase" ? "var(--danger-subtle)" : action === "Reduce" ? (isReductionAdvisory ? "var(--warning-subtle)" : "var(--success-subtle)") : "var(--warning-subtle)",
                    color: action === "Increase" ? "var(--danger)" : action === "Reduce" ? (isReductionAdvisory ? "var(--warning)" : "var(--success)") : "var(--warning)",
                    border: `1px solid ${action === "Increase" ? "var(--danger-border)" : action === "Reduce" ? (isReductionAdvisory ? "var(--warning-border)" : "var(--success-border)") : "var(--warning-border)"}`,
                  }}
                >
                  {action}
                </span>
                {isReductionAdvisory && (
                  <span
                    className="badge"
                    style={{
                      fontSize: "12px",
                      padding: "3px 10px",
                      fontWeight: "600",
                      background: "rgba(234, 179, 8, 0.15)",
                      color: "var(--warning)",
                      border: "1px solid var(--warning-border)",
                    }}
                  >
                    Operational Action: Keep (Candidate reduction advisory only; current allocation retained)
                  </span>
                )}
              </div>
              <span className="badge badge-neutral">Target: {selectedNamespace}/{selectedDeploymentName}:{activeContainerName}</span>
            </div>

            <p style={{ fontSize: "13px", color: "var(--text-muted)", lineHeight: "1.5", margin: 0 }}>
              <strong>Policy Rationale:</strong> {(actionReason || "")
                .replace("Resource reduction safe:", "Advisory reduction:")
                .replace("(zero throttle/OOM risk)", "(zero limit exceedance observed in current low-activity window)")
                .replace("and all safety gates satisfied.", "all gating checks satisfied for current window.")}
              {action === "Reduce" && (
                <span style={{ fontStyle: "italic", color: "var(--text-dim)", marginLeft: "4px" }}>
                  (Advisory sizing only; not applied to cluster resources.)
                </span>
              )}
            </p>

            {/* Evidence Context & Limitation Disclosures */}
            {isReferenceWorkload ? (
              <div style={{ marginTop: "12px", padding: "10px 14px", background: "var(--bg-subtle)", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-sm)", fontSize: "12px", color: "var(--text-muted)", lineHeight: "1.5" }}>
                <strong>CFS Telemetry Context (PHP Reference):</strong> Current live telemetry reports <code>MEASURED_ZERO</code> (0 throttled / 72 quota periods) during near-idle observation (~0.05m CPU, 9.2 MiB RAM). Separately, historical PHP benchmark stress (500m limit) showed 29/37 runs (78.4%) reached ≥90% peak CFS throttling (historical avg peak: 95.89%, active mean: 79.61%). Zero throttling in the current low-activity window does not guarantee throttle-free execution under active load.
              </div>
            ) : (
              <div style={{ marginTop: "12px", padding: "10px 14px", background: "var(--bg-subtle)", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-sm)", fontSize: "12px", color: "var(--text-muted)", lineHeight: "1.5" }}>
                <strong>Validation Notice (Node.js Candidate):</strong> Unvalidated workload type. The operational action is strictly <code>Keep</code> (current manifest allocation retained); candidate reduction values are advisory only and no resource modification has been applied to Kubernetes.
              </div>
            )}

            {safetyWarnings.length > 0 && (
              <div style={{ marginTop: "12px", padding: "10px 14px", background: "var(--warning-subtle)", border: "1px solid var(--warning-border)", borderRadius: "var(--radius-sm)", color: "var(--warning)", fontSize: "12px" }}>
                <strong>Safety Gate Active:</strong> {safetyWarnings.join(" ")}
              </div>
            )}
          </div>

          {/* Total Deployment Allocation Banner (Separate from per-container sizing; rendered only when desired_replicas > 1) */}
          {allocReplicas > 1 && allocCpuReq != null && (
            <div className="saas-card" style={{ marginBottom: "24px", background: "var(--bg-subtle)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px", flexWrap: "wrap", gap: "8px" }}>
                <div>
                  <h4 style={{ fontSize: "14px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                    Total Deployment Allocation ({allocReplicas} Replica{allocReplicas === 1 ? "" : "s"})
                  </h4>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    Calculated aggregate demand across all pod replicas sharing the recommended Pod specification.
                  </span>
                </div>
                <span className="badge badge-primary">Scope: Deployment Aggregate</span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "10px", marginTop: "10px" }}>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total CPU Request</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {allocCpuReq}m
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total CPU Limit</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {allocCpuLim != null ? `${allocCpuLim}m` : "Not provided"}
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total Mem Request</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {allocMemReq} MiB
                  </strong>
                </div>
                <div style={{ padding: "10px 12px", background: "var(--bg-card)", borderRadius: "var(--radius-sm)" }}>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", display: "block" }}>Total Mem Limit</span>
                  <strong style={{ fontSize: "16px", color: "var(--text-main)" }}>
                    {allocMemLim != null ? `${allocMemLim} MiB` : "Not provided"}
                  </strong>
                </div>
              </div>
            </div>
          )}

          {/* Sizing Comparison Table */}
          <div className="saas-card">
            <div className="saas-card-header">
              <h3 className="saas-card-title">
                <CpuIcon size={18} />
                Detailed Per-Container Resource Delta Table
              </h3>
              <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                <span className="badge badge-primary">
                  {drivers.cpu_request_driver === "forecast_mean"
                    ? "Driver: Forward Forecast (Mean)"
                    : drivers.cpu_request_driver === "historical_p90"
                    ? "Driver: Historical Demand (P90)"
                    : "Driver information unavailable"}
                </span>
                <span className="badge badge-primary">OOM Headroom: +20%</span>
                <span className="badge badge-neutral">Advisory Comparison</span>
              </div>
            </div>

            <div className="saas-table-wrap">
              <table className="saas-table">
                <thead>
                  <tr>
                    <th>Resource Specification</th>
                    <th>Current Allocation</th>
                    <th>{isReductionAdvisory ? "Candidate Recommendation (Advisory Only)" : "K8sight Recommendation"}</th>
                    <th>Absolute Delta (&Delta;)</th>
                    <th>Percentage Change</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td><strong>CPU Request</strong></td>
                    <td>{hasCpuReqBaseline ? `${baseline.cpu_request_mc}m` : "Unset"}</td>
                    <td>{rec.cpu_request_mc != null ? `${rec.cpu_request_mc}m` : "—"}</td>
                    <td>{cpuReqDelta !== null ? `${cpuReqDelta > 0 ? "+" : ""}${cpuReqDelta}m` : "—"}</td>
                    <td>{cpuReqPct !== null ? `${cpuReqPct > 0 ? "+" : ""}${cpuReqPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-primary">Dynamic Headroom</span></td>
                  </tr>
                  <tr>
                    <td><strong>CPU Limit</strong></td>
                    <td>{hasCpuLimBaseline ? `${baseline.cpu_limit_mc}m` : "Unset"}</td>
                    <td>{rec.cpu_limit_mc != null ? `${rec.cpu_limit_mc}m` : "—"}</td>
                    <td>{cpuLimDelta !== null ? `${cpuLimDelta > 0 ? "+" : ""}${cpuLimDelta}m` : "—"}</td>
                    <td>{cpuLimPct !== null ? `${cpuLimPct > 0 ? "+" : ""}${cpuLimPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-primary">Limit Guard</span></td>
                  </tr>
                  <tr>
                    <td><strong>Memory Request</strong></td>
                    <td>{hasMemReqBaseline ? `${baseline.mem_request_mib} MiB` : "Unset"}</td>
                    <td>{memReq != null ? `${memReq} MiB` : "—"}</td>
                    <td>{memReqDelta !== null ? `${memReqDelta > 0 ? "+" : ""}${memReqDelta} MiB` : "—"}</td>
                    <td>{memReqPct !== null ? `${memReqPct > 0 ? "+" : ""}${memReqPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-success">Guaranteed Working Set</span></td>
                  </tr>
                  <tr>
                    <td><strong>Memory Limit</strong></td>
                    <td>{hasMemLimBaseline ? `${baseline.mem_limit_mib} MiB` : "Unset"}</td>
                    <td>{memLim != null ? `${memLim} MiB` : "—"}</td>
                    <td>{memLimDelta !== null ? `${memLimDelta > 0 ? "+" : ""}${memLimDelta} MiB` : "—"}</td>
                    <td>{memLimPct !== null ? `${memLimPct > 0 ? "+" : ""}${memLimPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-success">OOM Safety Ceiling</span></td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "6px", marginTop: "12px", fontSize: "12px", color: "var(--text-muted)" }}>
              <div>
                <strong>CPU Sizing Policy:</strong> Calculated with +15% CPU request headroom over P90 (10m minimum floor) and +30% CPU limit headroom over P99 based on trailing telemetry window. Does not protect against unmodeled traffic spikes.
              </div>
              <div>
                <strong>Memory Sizing Policy:</strong> Calculated with +15% memory request headroom over P90 and +20% memory limit headroom over P99/max (16Mi minimum floor) based on trailing telemetry window. Provides configured memory headroom based on historical demand; unexpected memory spikes may still cause OOM kills.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
