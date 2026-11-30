import React, { useState, useEffect, useMemo } from "react";
import { useWorkload } from "../context/WorkloadContext";
import { api } from "../services/api";
import {
  ServerIcon,
  RefreshIcon,
  CpuIcon,
  ShieldAlertIcon,
  IntelligenceIcon,
  ExternalLinkIcon,
} from "../components/Icons";
import StatusBadge from "../components/StatusBadge";
import DataSourceTag from "../components/DataSourceTag";
import "../styles/page.css";
import "../styles/saas-ui.css";

function num(val, digits = 2) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toFixed(digits);
}

export default function WorkloadsPage() {
  const {
    namespaces,
    discovery,
    loading,
    error,
    clusterStatus,
    selectedNamespace,
    selectedDeploymentName,
    selectedWorkload,
    deploymentsInNamespace,
    applicationCandidatesInNamespace,
    isReferenceWorkload,
    selectedTelemetry,
    telemetryLoading,
    telemetryError,
    refreshTelemetry,
    selectNamespace,
    selectDeployment,
    resetToReferenceWorkload,
    refreshWorkloads,
  } = useWorkload();

  const [activeTab, setActiveTab] = useState("applications"); // "all" | "applications"
  const [showPatterns, setShowPatterns] = useState(false);
  const [legacyPatterns, setLegacyPatterns] = useState(null);

  // Fetch legacy synthetic patterns for Stage 1 compatibility tab
  useEffect(() => {
    api.workloads()
      .then((data) => setLegacyPatterns(data))
      .catch(() => { });
  }, []);

  // Filter deployments according to active tab
  const filteredDeployments = useMemo(() => {
    if (activeTab === "applications") {
      return applicationCandidatesInNamespace;
    }
    return deploymentsInNamespace;
  }, [activeTab, applicationCandidatesInNamespace, deploymentsInNamespace]);

  // Aggregate container specs from selected workload's pods
  const aggregatedContainers = useMemo(() => {
    if (!selectedWorkload?.pods?.length) return [];
    const map = new Map();
    for (const pod of selectedWorkload.pods) {
      for (const c of pod.containers || []) {
        if (!map.has(c.name)) {
          map.set(c.name, {
            ...c,
            instancesCount: 1,
          });
        } else {
          const existing = map.get(c.name);
          existing.instancesCount += 1;
        }
      }
    }
    return Array.from(map.values());
  }, [selectedWorkload]);

  // Compute resource totals for selected workload
  const resourceTotals = useMemo(() => {
    let cpuReq = 0;
    let cpuLim = 0;
    let memReq = 0;
    let memLim = 0;
    let hasCpuReq = false;
    let hasCpuLim = false;
    let hasMemReq = false;
    let hasMemLim = false;

    for (const c of aggregatedContainers) {
      if (c.cpu_request_mc != null) {
        cpuReq += Number(c.cpu_request_mc);
        hasCpuReq = true;
      }
      if (c.cpu_limit_mc != null) {
        cpuLim += Number(c.cpu_limit_mc);
        hasCpuLim = true;
      }
      if (c.memory_request_mib != null) {
        memReq += Number(c.memory_request_mib);
        hasMemReq = true;
      }
      if (c.memory_limit_mib != null) {
        memLim += Number(c.memory_limit_mib);
        hasMemLim = true;
      }
    }

    return {
      cpuReq: hasCpuReq ? `${cpuReq}m` : "Unset",
      cpuLim: hasCpuLim ? `${cpuLim}m` : "Unset",
      memReq: hasMemReq ? `${memReq} MiB` : "Unset",
      memLim: hasMemLim ? `${memLim} MiB` : "Unset",
      isUnset: !hasCpuReq && !hasMemReq,
    };
  }, [aggregatedContainers]);

  const clusterSummary = discovery?.summary || {
    total_namespaces: namespaces.length,
    total_deployments: 0,
    total_pods: 0,
    application_candidates_count: 0,
  };

  return (
    <div className="page" style={{ paddingBottom: "48px" }}>
      {/* Header Bar */}
      <div className="page-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "20px" }}>
        <div>
          <h1 style={{ fontSize: "24px", fontWeight: "700", color: "var(--text-main)", marginBottom: "4px" }}>
            Kubernetes Workloads & Discovery
          </h1>
          <p className="page-subtitle" style={{ color: "var(--text-muted)", fontSize: "14px", margin: 0 }}>
            Automatically discover, select, and inspect namespaces, deployments, and pods across the connected Kubernetes cluster.
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={refreshWorkloads}
            disabled={loading}
            title="Refresh cluster inventory"
          >
            <RefreshIcon size={14} spinning={loading} />
            <span>{loading ? "Discovering..." : "Refresh Discovery"}</span>
          </button>
        </div>
      </div>

      {/* Cluster Disconnection / Error Alert */}
      {clusterStatus.connected === false && (
        <div className="saas-alert saas-alert-danger" style={{ marginBottom: "20px" }}>
          <ShieldAlertIcon size={20} />
          <div style={{ flex: 1 }}>
            <strong>Cluster Connection Error:</strong> {error || "Unable to reach Kubernetes API server."}
            <div style={{ marginTop: "4px", fontSize: "12px", opacity: 0.9 }}>
              Verify that Docker Desktop or Minikube is active and that your kubeconfig file is valid.
            </div>
          </div>
        </div>
      )}

      {/* Cluster Summary Metrics Strip */}
      <div className="grid-cols-4" style={{ marginBottom: "20px" }}>
        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Cluster Status</span>
            <div className="stat-icon">
              <ServerIcon size={16} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value" style={{ fontSize: "18px" }}>
              {clusterStatus.connected ? "Connected" : "Disconnected"}
            </span>
          </div>
          <div className="stat-footer">
            <span className={`badge ${clusterStatus.connected ? "badge-success" : "badge-danger"}`}>
              {clusterStatus.connected && <span className="pulse-dot" />}
              {discovery?.cluster?.context || "Kubernetes"}
            </span>
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Namespaces</span>
            <div className="stat-icon">
              <ServerIcon size={16} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value">{clusterSummary.total_namespaces}</span>
            <span className="stat-unit">discovered</span>
          </div>
          <div className="stat-footer">
            <span>Selected: <strong>{selectedNamespace}</strong></span>
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Deployments</span>
            <div className="stat-icon">
              <ServerIcon size={16} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value">{clusterSummary.total_deployments}</span>
            <span className="stat-unit">total</span>
          </div>
          <div className="stat-footer">
            <span>{clusterSummary.application_candidates_count} application candidate(s)</span>
          </div>
        </div>

        <div className="stat-card">
          <div className="stat-header">
            <span className="stat-label">Cluster Pods</span>
            <div className="stat-icon">
              <CpuIcon size={16} />
            </div>
          </div>
          <div className="stat-body">
            <span className="stat-value">{clusterSummary.total_pods}</span>
            <span className="stat-unit">running</span>
          </div>
          <div className="stat-footer">
            <span>Across active namespaces</span>
          </div>
        </div>
      </div>

      {/* Active Workload Summary Strip */}
      <div className="saas-card" style={{ marginBottom: "20px", padding: "14px 20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
            <ServerIcon size={18} style={{ color: "var(--primary)" }} />
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>Active Target:</span>
                <strong style={{ fontSize: "15px", color: "var(--text-main)" }}>
                  {selectedNamespace}/{selectedDeploymentName || "None"}
                </strong>
                <span className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`} style={{ fontSize: "11px" }}>
                  {isReferenceWorkload ? "Reference Workload" : "Validation Candidate"}
                </span>
                {selectedWorkload && (
                  <span className={`badge ${selectedWorkload.status === "Healthy" ? "badge-success" : "badge-warning"}`} style={{ fontSize: "11px" }}>
                    {selectedWorkload.status}
                  </span>
                )}
              </div>
            </div>
          </div>

          {!isReferenceWorkload && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={resetToReferenceWorkload}
              style={{ fontSize: "12px", padding: "4px 10px" }}
              title="Switch back to reference benchmark application"
            >
              Reset to Reference (php-apache)
            </button>
          )}
        </div>
      </div>

      {/* Namespace Selector Strip */}
      <div className="saas-card" style={{ marginBottom: "24px", padding: "16px 20px" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "12px" }}>
          <div style={{ fontSize: "13px", fontWeight: "600", color: "var(--text-main)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
            Cluster Namespaces ({namespaces.length})
          </div>
          <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
            Select a namespace to inspect its workloads
          </div>
        </div>

        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          {namespaces.map((ns) => {
            const isSelected = ns.name === selectedNamespace;
            return (
              <button
                key={ns.name}
                type="button"
                onClick={() => selectNamespace(ns.name)}
                style={{
                  padding: "10px 14px",
                  borderRadius: "8px",
                  border: isSelected
                    ? "1px solid var(--primary, #8b5cf6)"
                    : "1px solid var(--border-card)",
                  background: isSelected
                    ? "var(--primary-subtle, rgba(139, 92, 246, 0.12))"
                    : "var(--bg-subtle, rgba(255, 255, 255, 0.03))",
                  cursor: "pointer",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "flex-start",
                  gap: "4px",
                  transition: "all 0.18s ease",
                  minWidth: "140px",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%", gap: "8px" }}>
                  <strong style={{ fontSize: "13px", color: isSelected ? "var(--primary, #8b5cf6)" : "var(--text-main)" }}>
                    {ns.name}
                  </strong>
                  <span
                    className={`badge ${ns.is_system ? "badge-neutral" : "badge-primary"}`}
                    style={{ fontSize: "10px", padding: "1px 5px" }}
                  >
                    {ns.is_system ? "System" : "App NS"}
                  </span>
                </div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                  {ns.deployment_count} deploy • {ns.pod_count} pod{ns.pod_count === 1 ? "" : "s"}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Main Two-Column Layout: Deployments List (Left) & Selected Workload Inspector (Right) */}
      <div className="grid-cols-1-2" style={{ alignItems: "start" }}>
        {/* Left Column: Deployments in Selected Namespace */}
        <div className="saas-card" style={{ padding: "20px" }}>
          <div className="saas-card-header" style={{ marginBottom: "16px" }}>
            <div>
              <div className="saas-card-title">
                Deployments in {selectedNamespace}
              </div>
              <div className="saas-card-subtitle">
                {deploymentsInNamespace.length} deployment(s) discovered
              </div>
            </div>

            {/* Filter Tabs */}
            <div style={{ display: "flex", gap: "6px" }}>
              <button
                type="button"
                className={`btn ${activeTab === "all" ? "btn-primary" : "btn-secondary"}`}
                style={{ padding: "4px 8px", fontSize: "11px" }}
                onClick={() => setActiveTab("all")}
              >
                All ({deploymentsInNamespace.length})
              </button>
              <button
                type="button"
                className={`btn ${activeTab === "applications" ? "btn-primary" : "btn-secondary"}`}
                style={{ padding: "4px 8px", fontSize: "11px" }}
                onClick={() => setActiveTab("applications")}
              >
                Apps ({applicationCandidatesInNamespace.length})
              </button>
            </div>
          </div>

          {/* Empty State for Namespaces with 0 Deployments */}
          {deploymentsInNamespace.length === 0 ? (
            <div style={{ padding: "32px 16px", textAlign: "center", color: "var(--text-muted)" }}>
              <ServerIcon size={32} style={{ opacity: 0.4, marginBottom: "12px" }} />
              <div style={{ fontSize: "14px", fontWeight: "600", color: "var(--text-main)" }}>
                No Deployments Found
              </div>
              <div style={{ fontSize: "12px", marginTop: "4px", lineHeight: "1.5" }}>
                Namespace <code>{selectedNamespace}</code> contains no deployments.
                {selectedNamespace.startsWith("kube-") && " This is a specialized Kubernetes system namespace for cluster state and node leases."}
              </div>
            </div>
          ) : filteredDeployments.length === 0 ? (
            <div style={{ padding: "24px 16px", textAlign: "center", color: "var(--text-muted)" }}>
              <div style={{ fontSize: "13px" }}>
                No application workloads in <code>{selectedNamespace}</code>.
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ marginTop: "12px", fontSize: "11px" }}
                onClick={() => setActiveTab("all")}
              >
                View Infrastructure Deployments ({deploymentsInNamespace.length})
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              {filteredDeployments.map((dep) => {
                const isSelected = dep.name === selectedDeploymentName;
                const isRef = dep.name === "php-apache" && dep.namespace === "default";

                return (
                  <div
                    key={dep.name}
                    onClick={() => selectDeployment(dep.name)}
                    style={{
                      padding: "14px",
                      borderRadius: "8px",
                      border: isSelected
                        ? "1px solid var(--primary, #8b5cf6)"
                        : "1px solid var(--border-card)",
                      background: isSelected
                        ? "var(--primary-subtle, rgba(139, 92, 246, 0.09))"
                        : "var(--bg-subtle, rgba(255, 255, 255, 0.02))",
                      cursor: "pointer",
                      transition: "all 0.18s ease",
                      position: "relative",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "6px" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <strong style={{ fontSize: "14px", color: isSelected ? "var(--primary, #8b5cf6)" : "var(--text-main)" }}>
                          {dep.name}
                        </strong>
                        {isRef && (
                          <span className="badge badge-success" style={{ fontSize: "10px", padding: "1px 6px" }}>
                            Reference
                          </span>
                        )}
                      </div>
                      <span className={`badge ${dep.status === "Healthy" ? "badge-success" : "badge-warning"}`}>
                        {dep.status}
                      </span>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap", fontSize: "11px", color: "var(--text-muted)", marginBottom: "8px" }}>
                      <span className={`badge ${dep.is_application_candidate ? "badge-primary" : "badge-neutral"}`} style={{ fontSize: "10px" }}>
                        {dep.is_application_candidate ? "Application Candidate" : "Infrastructure"}
                      </span>
                      <span>•</span>
                      <span>Replicas: <strong>{dep.ready_replicas}/{dep.desired_replicas}</strong></span>
                      <span>•</span>
                      <span>{dep.pod_count} Pod{dep.pod_count === 1 ? "" : "s"}</span>
                    </div>

                    <div style={{ fontSize: "11px", color: "var(--text-dim)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {dep.classification_reason}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Column: Selected Workload Detailed Inspector */}
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
          {selectedWorkload ? (
            <>
              {/* Workload Header & Spec Card */}
              <div className="saas-card">
                <div className="saas-card-header">
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: "10px", marginBottom: "4px" }}>
                      <h2 style={{ fontSize: "18px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
                        {selectedWorkload.name}
                      </h2>
                      <span className={`badge ${selectedWorkload.status === "Healthy" ? "badge-success" : "badge-warning"}`}>
                        {selectedWorkload.status}
                      </span>
                      <span className={`badge ${selectedWorkload.is_application_candidate ? "badge-primary" : "badge-neutral"}`}>
                        {selectedWorkload.workload_type}
                      </span>
                    </div>
                    <div className="saas-card-subtitle">
                      Namespace: <strong>{selectedWorkload.namespace}</strong> • Strategy: {selectedWorkload.strategy} • Created: {new Date(selectedWorkload.creation_timestamp).toLocaleString()}
                    </div>
                  </div>

                  <div>
                    {isReferenceWorkload ? (
                      <span className="badge badge-success" style={{ padding: "6px 12px", fontSize: "12px" }}>
                        ✓ Active Telemetry Workload
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => selectDeployment(selectedWorkload.name)}
                        style={{ fontSize: "12px" }}
                      >
                        Selected for Inspection
                      </button>
                    )}
                  </div>
                </div>

                {/* Resource Allocations Strip */}
                <div className="grid-cols-4" style={{ marginBottom: "16px" }}>
                  <div className="stat-card" style={{ padding: "12px 14px" }}>
                    <span className="stat-label" style={{ fontSize: "11px" }}>Desired Replicas</span>
                    <span className="stat-value" style={{ fontSize: "20px" }}>{selectedWorkload.desired_replicas}</span>
                    <span className="stat-unit" style={{ fontSize: "11px" }}>Ready: {selectedWorkload.ready_replicas}</span>
                  </div>

                  <div className="stat-card" style={{ padding: "12px 14px" }}>
                    <span className="stat-label" style={{ fontSize: "11px" }}>Available Replicas</span>
                    <span className="stat-value" style={{ fontSize: "20px" }}>{selectedWorkload.available_replicas}</span>
                    <span className="stat-unit" style={{ fontSize: "11px" }}>Updated: {selectedWorkload.updated_replicas}</span>
                  </div>

                  <div className="stat-card" style={{ padding: "12px 14px" }}>
                    <span className="stat-label" style={{ fontSize: "11px" }}>Configured CPU</span>
                    <span className="stat-value" style={{ fontSize: "18px" }}>{resourceTotals.cpuReq}</span>
                    <span className="stat-unit" style={{ fontSize: "11px" }}>Limit: {resourceTotals.cpuLim}</span>
                  </div>

                  <div className="stat-card" style={{ padding: "12px 14px" }}>
                    <span className="stat-label" style={{ fontSize: "11px" }}>Configured Memory</span>
                    <span className="stat-value" style={{ fontSize: "18px" }}>{resourceTotals.memReq}</span>
                    <span className="stat-unit" style={{ fontSize: "11px" }}>Limit: {resourceTotals.memLim}</span>
                  </div>
                </div>
              </div>

              {/* Live Prometheus Telemetry Card (Phase 2.4 Workload-Aware Telemetry) */}
              <div className="saas-card">
                <div className="saas-card-header" style={{ marginBottom: "16px" }}>
                  <div>
                    <div className="saas-card-title">
                      Live Prometheus Telemetry
                      {selectedTelemetry?.available && (
                        <span className="badge badge-success" style={{ marginLeft: "6px", fontSize: "11px" }}>
                          <span className="pulse-dot" /> Live
                        </span>
                      )}
                    </div>
                    <div className="saas-card-subtitle">
                      {selectedTelemetry?.available ? (
                        <span>
                          Target: <strong>{selectedNamespace}/{selectedDeploymentName}</strong> • {selectedTelemetry.aggregation_mode === "deployment_sum" ? "Deployment aggregate" : (selectedTelemetry.aggregation_mode || "Deployment aggregate")} across {selectedTelemetry.pod_count || selectedWorkload.pods?.length || 1} pod(s)
                        </span>
                      ) : (
                        <span>Live Prometheus telemetry stream for {selectedNamespace}/{selectedDeploymentName}</span>
                      )}
                    </div>
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                    <DataSourceTag kind="live" label="Prometheus :9090" />
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={refreshTelemetry}
                      disabled={telemetryLoading}
                      style={{ padding: "4px 8px", fontSize: "11px" }}
                      title="Refresh live telemetry for selected workload"
                    >
                      <RefreshIcon size={12} spinning={telemetryLoading} />
                      <span>{telemetryLoading ? "Polling..." : "Refresh"}</span>
                    </button>
                  </div>
                </div>

                {/* Loading State */}
                {telemetryLoading && !selectedTelemetry && (
                  <div style={{ padding: "28px 16px", textAlign: "center", color: "var(--text-muted)" }}>
                    <RefreshIcon size={24} spinning={true} style={{ marginBottom: "8px", color: "var(--primary)" }} />
                    <div style={{ fontSize: "13px" }}>
                      Querying Prometheus for <code>{selectedNamespace}/{selectedDeploymentName}</code> telemetry...
                    </div>
                  </div>
                )}

                {/* Error / Unavailable Alert */}
                {selectedTelemetry && selectedTelemetry.available === false && (
                  <div className="saas-alert saas-alert-warning" style={{ margin: "0 0 16px 0", fontSize: "12px" }}>
                    <ShieldAlertIcon size={16} />
                    <div style={{ flex: 1 }}>
                      <strong>Telemetry Unavailable:</strong> {selectedTelemetry.reason || telemetryError || "No active telemetry found."}
                      <div style={{ marginTop: "4px", fontSize: "11px", opacity: 0.9 }}>
                        {selectedTelemetry.live_status === "no_pods" ? (
                          "This deployment currently has 0 running pods in the cluster."
                        ) : selectedTelemetry.live_status === "unavailable" ? (
                          "Unable to connect to Prometheus at localhost:9090. Verify that port-forwarding is running."
                        ) : (
                          "Prometheus scrape interval may still be pending for this workload. Try refreshing shortly."
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {/* Telemetry Available Content */}
                {selectedTelemetry?.available && (
                  <>
                    <div className="grid-cols-4" style={{ marginBottom: "18px" }}>
                      <div className="stat-card" style={{ padding: "12px 14px" }}>
                        <span className="stat-label" style={{ fontSize: "11px" }}>Current CPU Usage</span>
                        <span className="stat-value" style={{ fontSize: "20px", color: "var(--chart-cpu, #38bdf8)" }}>
                          {num(selectedTelemetry.latest_metrics?.cpu_millicores, 3)}
                        </span>
                        <span className="stat-unit" style={{ fontSize: "11px" }}>millicores (aggregate)</span>
                      </div>

                      <div className="stat-card" style={{ padding: "12px 14px" }}>
                        <span className="stat-label" style={{ fontSize: "11px" }}>Current Memory Usage</span>
                        <span className="stat-value" style={{ fontSize: "20px", color: "var(--chart-mem, #c084fc)" }}>
                          {num(selectedTelemetry.latest_metrics?.memory_mib, 2)}
                        </span>
                        <span className="stat-unit" style={{ fontSize: "11px" }}>MiB working set</span>
                      </div>

                      <div className="stat-card" style={{ padding: "12px 14px" }}>
                        <span className="stat-label" style={{ fontSize: "11px" }}>Sample Observations</span>
                        <span className="stat-value" style={{ fontSize: "20px" }}>{selectedTelemetry.count}</span>
                        <span className="stat-unit" style={{ fontSize: "11px" }}>points (15s cadence)</span>
                      </div>

                      <div className="stat-card" style={{ padding: "12px 14px" }}>
                        <span className="stat-label" style={{ fontSize: "11px" }}>Active Replicas</span>
                        <span className="stat-value" style={{ fontSize: "20px" }}>{selectedTelemetry.pod_count || 1}</span>
                        <span className="stat-unit" style={{ fontSize: "11px" }}>{selectedTelemetry.aggregation_mode === "deployment_sum" ? "Deployment aggregate" : (selectedTelemetry.aggregation_mode || "Deployment aggregate")}</span>
                      </div>
                    </div>

                    {/* Telemetry Series Summary & Recent Window Table */}
                    {selectedTelemetry.series?.length > 0 && (
                      <div style={{ marginTop: "12px" }}>
                        <div style={{ fontSize: "12px", fontWeight: "600", color: "var(--text-muted)", marginBottom: "8px", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                          Recent Telemetry Window (Latest 8 Scrapes)
                        </div>
                        <div className="saas-table-wrap">
                          <table className="saas-table">
                            <thead>
                              <tr>
                                <th>Timestamp</th>
                                <th>Observed CPU</th>
                                <th>Observed Memory</th>
                              </tr>
                            </thead>
                            <tbody>
                              {selectedTelemetry.series.slice(-8).reverse().map((pt, idx) => (
                                <tr key={pt.timestamp || idx}>
                                  <td style={{ fontFamily: "var(--font-mono)", fontSize: "11px" }}>
                                    {new Date(pt.timestamp * 1000).toLocaleTimeString()}
                                  </td>
                                  <td>
                                    <strong style={{ color: "var(--chart-cpu, #38bdf8)", fontFamily: "var(--font-mono)" }}>
                                      {num(pt.cpu_millicores, 3)} m
                                    </strong>
                                  </td>
                                  <td>
                                    <strong style={{ color: "var(--chart-mem, #c084fc)", fontFamily: "var(--font-mono)" }}>
                                      {num(pt.memory_mib, 2)} MiB
                                    </strong>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {/* Multi-Replica Pod Breakdown Table */}
                    {selectedTelemetry.pod_breakdown?.length > 1 && (
                      <div style={{ marginTop: "18px" }}>
                        <div style={{ fontSize: "12px", fontWeight: "600", color: "var(--text-muted)", marginBottom: "8px", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                          Multi-Replica Pod Breakdown ({selectedTelemetry.pod_breakdown.length} Replicas)
                        </div>
                        <div className="saas-table-wrap">
                          <table className="saas-table">
                            <thead>
                              <tr>
                                <th>Pod Name</th>
                                <th>Latest CPU</th>
                                <th>Latest Memory</th>
                                <th>Aggregation Role</th>
                              </tr>
                            </thead>
                            <tbody>
                              {selectedTelemetry.pod_breakdown.map((pb) => (
                                <tr key={pb.pod}>
                                  <td><code style={{ fontSize: "12px" }}>{pb.pod}</code></td>
                                  <td style={{ color: "var(--chart-cpu, #38bdf8)", fontWeight: "600", fontFamily: "var(--font-mono)" }}>
                                    {num(pb.latest_cpu_mc, 3)} m
                                  </td>
                                  <td style={{ color: "var(--chart-mem, #c084fc)", fontWeight: "600", fontFamily: "var(--font-mono)" }}>
                                    {num(pb.latest_memory_mib, 2)} MiB
                                  </td>
                                  <td><span className="badge badge-neutral">Replica Share</span></td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>

              {/* Containers Specification Table */}
              <div className="saas-card">
                <div className="saas-card-header" style={{ marginBottom: "12px" }}>
                  <div className="saas-card-title">
                    Container Specifications ({aggregatedContainers.length})
                  </div>
                  <DataSourceTag kind="live" label="K8s Pod Spec" />
                </div>

                <div className="saas-table-wrap">
                  <table className="saas-table">
                    <thead>
                      <tr>
                        <th>Container Name</th>
                        <th>Image</th>
                        <th>CPU Request</th>
                        <th>CPU Limit</th>
                        <th>Memory Request</th>
                        <th>Memory Limit</th>
                        <th>Restarts</th>
                      </tr>
                    </thead>
                    <tbody>
                      {aggregatedContainers.map((c) => (
                        <tr key={c.name}>
                          <td><strong>{c.name}</strong></td>
                          <td style={{ fontFamily: "var(--font-mono)", fontSize: "11px", maxWidth: "240px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {c.image}
                          </td>
                          <td>
                            {c.cpu_request_mc != null ? `${c.cpu_request_mc}m` : <span style={{ color: "var(--text-dim)" }}>Unset</span>}
                          </td>
                          <td>
                            {c.cpu_limit_mc != null ? `${c.cpu_limit_mc}m` : <span style={{ color: "var(--text-dim)" }}>Unset</span>}
                          </td>
                          <td>
                            {c.memory_request_mib != null ? `${c.memory_request_mib} MiB` : <span style={{ color: "var(--text-dim)" }}>Unset</span>}
                          </td>
                          <td>
                            {c.memory_limit_mib != null ? `${c.memory_limit_mib} MiB` : <span style={{ color: "var(--text-dim)" }}>Unset</span>}
                          </td>
                          <td>{c.restart_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Associated Pods Table */}
              <div className="saas-card">
                <div className="saas-card-header" style={{ marginBottom: "12px" }}>
                  <div>
                    <div className="saas-card-title">
                      Associated Pods ({selectedWorkload.pods?.length || 0})
                    </div>
                    <div className="saas-card-subtitle">
                      Hierarchy: ReplicaSet <code>{selectedWorkload.pods?.[0]?.owning_controller?.intermediate_name || "—"}</code> → Pods
                    </div>
                  </div>
                  <DataSourceTag kind="live" label="K8s API" />
                </div>

                <div className="saas-table-wrap">
                  <table className="saas-table">
                    <thead>
                      <tr>
                        <th>Pod Name</th>
                        <th>Phase</th>
                        <th>Ready</th>
                        <th>Node</th>
                        <th>Pod IP</th>
                        <th>Restarts</th>
                        <th>Start Time</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(selectedWorkload.pods || []).map((pod) => (
                        <tr key={pod.name}>
                          <td>
                            <strong style={{ fontFamily: "var(--font-mono)", fontSize: "12px" }}>
                              {pod.name}
                            </strong>
                          </td>
                          <td>
                            <StatusBadge status={pod.phase} />
                          </td>
                          <td>
                            <span className={`badge ${pod.ready ? "badge-success" : "badge-danger"}`}>
                              {pod.ready ? "Ready" : "Not Ready"}
                            </span>
                          </td>
                          <td style={{ fontSize: "12px" }}>{pod.node_name || "—"}</td>
                          <td style={{ fontFamily: "var(--font-mono)", fontSize: "11px" }}>{pod.pod_ip || "—"}</td>
                          <td>{pod.restart_count}</td>
                          <td style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                            {pod.start_time ? new Date(pod.start_time).toLocaleTimeString() : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
              <ServerIcon size={36} style={{ opacity: 0.3, marginBottom: "12px" }} />
              <div style={{ fontSize: "16px", fontWeight: "600", color: "var(--text-main)" }}>
                No Workload Selected
              </div>
              <div style={{ fontSize: "13px", marginTop: "4px" }}>
                Select a deployment from the left to inspect its Kubernetes specifications and associated pods.
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Stage 1 Synthetic Training Patterns Preservation Accordion */}
      {isReferenceWorkload && (
        <div className="saas-card" style={{ marginTop: "32px" }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              cursor: "pointer",
            }}
            onClick={() => setShowPatterns(!showPatterns)}
          >
            <div>
              <div className="saas-card-title">
                PHP-Apache Reference Training Patterns
              </div>
              <div className="saas-card-subtitle">
                Locust workload patterns used to generate reference training and evaluation data
              </div>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <span className="badge badge-neutral">
                {showPatterns ? "Hide Details" : "Show 5 Patterns"}
              </span>
            </div>
          </div>

          {showPatterns && legacyPatterns && (
            <div style={{ marginTop: "20px", paddingTop: "16px", borderTop: "1px solid var(--border-subtle)" }}>
              <div className="grid-cols-3" style={{ marginBottom: "20px" }}>
                {legacyPatterns.patterns.map((p) => (
                  <div key={p.id} className="stat-card" style={{ padding: "16px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <strong style={{ fontSize: "14px", color: "var(--text-main)" }}>{p.name}</strong>
                      <span className="badge badge-neutral">{p.observed_samples} samples</span>
                    </div>
                    <p style={{ fontSize: "12px", color: "var(--text-muted)", margin: "8px 0" }}>
                      {p.description}
                    </p>
                    <div style={{ fontSize: "11px", color: "var(--text-dim)" }}>
                      Duration: {p.duration_seconds}s • Config: {p.config}
                    </div>
                  </div>
                ))}
              </div>

              <div className="saas-table-wrap">
                <table className="saas-table">
                  <thead>
                    <tr>
                      <th>Pattern</th>
                      <th>Duration</th>
                      <th>Configuration</th>
                      <th>Samples</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {legacyPatterns.patterns.map((p) => (
                      <tr key={p.id}>
                        <td><strong>{p.name}</strong></td>
                        <td>{p.duration_seconds}s</td>
                        <td>{p.config}</td>
                        <td>{p.observed_samples}</td>
                        <td>
                          <StatusBadge status={p.controls_enabled ? "Enabled" : "Disabled"} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
