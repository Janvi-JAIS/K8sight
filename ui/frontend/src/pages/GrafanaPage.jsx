import React, { useState, useEffect, useMemo } from "react";
import { useWorkload } from "../context/WorkloadContext";
import { GRAFANA_URL } from "../services/api";
import { GrafanaIcon, ExternalLinkIcon, RefreshIcon, ShieldAlertIcon } from "../components/Icons";

export default function GrafanaPage() {
  const [frameState, setFrameState] = useState("loading");
  const [retry, setRetry] = useState(0);

  const {
    selectedNamespace,
    selectedDeploymentName,
    selectedContainer,
    availableContainers,
    isReferenceWorkload,
    selectedWorkload,
    discovery,
    switchToWorkload,
    selectedWorkloadKey,
  } = useWorkload();

  // Resolve actual pods for the selected namespace and deployment from K8sight cluster discovery API
  const activePods = useMemo(() => {
    // 1. Check selectedWorkload
    if (
      selectedWorkload?.name === selectedDeploymentName &&
      (selectedWorkload?.namespace === selectedNamespace || !selectedWorkload?.namespace) &&
      Array.isArray(selectedWorkload?.pods) &&
      selectedWorkload.pods.length > 0
    ) {
      return selectedWorkload.pods
        .map((p) => p?.name || (typeof p === "string" ? p : null))
        .filter(Boolean);
    }
    // 2. Check application_candidates in discovery
    if (Array.isArray(discovery?.application_candidates)) {
      const cand = discovery.application_candidates.find(
        (c) => c.namespace === selectedNamespace && c.name === selectedDeploymentName
      );
      if (Array.isArray(cand?.pods) && cand.pods.length > 0) {
        return cand.pods
          .map((p) => p?.name || (typeof p === "string" ? p : null))
          .filter(Boolean);
      }
    }
    // 3. Check namespaces in discovery
    if (Array.isArray(discovery?.namespaces)) {
      const targetNs = discovery.namespaces.find((n) => n.name === selectedNamespace);
      const targetDep = targetNs?.deployments?.find((d) => d.name === selectedDeploymentName);
      if (Array.isArray(targetDep?.pods) && targetDep.pods.length > 0) {
        return targetDep.pods
          .map((p) => p?.name || (typeof p === "string" ? p : null))
          .filter(Boolean);
      }
    }
    return [];
  }, [selectedWorkload, discovery, selectedNamespace, selectedDeploymentName]);

  const activeContainer = useMemo(() => {
    if (selectedContainer) return selectedContainer;
    if (availableContainers.length === 1) return availableContainers[0];
    if (Array.isArray(selectedWorkload?.containers) && selectedWorkload.containers.length === 1) {
      return selectedWorkload.containers[0]?.name || "All";
    }
    if (Array.isArray(discovery?.application_candidates)) {
      const cand = discovery.application_candidates.find(
        (c) => c.namespace === selectedNamespace && c.name === selectedDeploymentName
      );
      if (Array.isArray(cand?.containers) && cand.containers.length === 1) {
        return cand.containers[0]?.name || "All";
      }
    }
    return availableContainers[0] || "All";
  }, [selectedContainer, availableContainers, selectedWorkload, discovery, selectedNamespace, selectedDeploymentName]);

  const baseDashboardUrl = `${GRAFANA_URL}/d/k8sight-universal/k8sight-universal-workload-monitoring`;

  // Construct direct URL (standalone browser tab) with active workload variables
  const directUrl = useMemo(() => {
    const params = new URLSearchParams();
    params.set("orgId", "1");
    params.set("from", "now-15m");
    params.set("to", "now");
    params.set("var-namespace", selectedNamespace || "default");
    params.set("var-deployment", selectedDeploymentName || "php-apache");
    if (activePods.length === 0) {
      params.set("var-pod", "All");
    } else if (activePods.length === 1) {
      params.set("var-pod", activePods[0]);
    } else {
      // Support multiple pods / replicas dynamically
      for (const podName of activePods) {
        params.append("var-pod", podName);
      }
    }
    params.set("var-container", activeContainer);
    return `${baseDashboardUrl}?${params.toString()}`;
  }, [baseDashboardUrl, selectedNamespace, selectedDeploymentName, activePods, activeContainer]);

  // Construct embedded iframe URL with kiosk=1
  const embedUrl = useMemo(() => `${directUrl}&kiosk=1`, [directUrl]);

  // When selection changes, reset frameState to loading
  useEffect(() => {
    setFrameState("loading");
    const timer = window.setTimeout(
      () => setFrameState((state) => (state === "loading" ? "blocked" : state)),
      12000
    );
    return () => window.clearTimeout(timer);
  }, [embedUrl, retry]);

  return (
    <div className="grafana-page">
      {/* Page Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "20px", flexWrap: "wrap", gap: "12px" }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`}>
              {isReferenceWorkload ? "Reference Workload" : "Candidate Workload"}
            </span>
            <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)", margin: 0 }}>
              Universal Telemetry Dashboard
            </h2>
          </div>
          <p style={{ fontSize: "13px", color: "var(--text-muted)", margin: "4px 0 0 0" }}>
            Live Prometheus telemetry mapped dynamically to <strong>{selectedDeploymentName}</strong> (namespace: <code>{selectedNamespace}</code>, container: <code>{activeContainer}</code>, pods: <code>{activePods.length > 0 ? activePods.join(", ") : "All"}</code>).
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          {/* Quick Workload Switcher */}
          {switchToWorkload && (
            <div style={{ display: "inline-flex", background: "var(--bg-subtle, #1e293b)", padding: "3px", borderRadius: "8px", border: "1px solid var(--border-subtle, #334155)" }}>
              <button
                type="button"
                className={`btn btn-sm ${selectedWorkloadKey === "php-apache" ? "btn-primary" : "btn-ghost"}`}
                style={{
                  fontSize: "12px",
                  padding: "4px 10px",
                  borderRadius: "6px",
                  border: "none",
                  background: selectedWorkloadKey === "php-apache" ? "var(--primary, #3b82f6)" : "transparent",
                  color: selectedWorkloadKey === "php-apache" ? "#ffffff" : "var(--text-muted, #94a3b8)",
                  cursor: "pointer",
                  fontWeight: selectedWorkloadKey === "php-apache" ? "600" : "400"
                }}
                onClick={() => switchToWorkload("php-apache")}
              >
                PHP-Apache (default)
              </button>
              <button
                type="button"
                className={`btn btn-sm ${selectedWorkloadKey === "node-app" ? "btn-primary" : "btn-ghost"}`}
                style={{
                  fontSize: "12px",
                  padding: "4px 10px",
                  borderRadius: "6px",
                  border: "none",
                  background: selectedWorkloadKey === "node-app" ? "var(--primary, #3b82f6)" : "transparent",
                  color: selectedWorkloadKey === "node-app" ? "#ffffff" : "var(--text-muted, #94a3b8)",
                  cursor: "pointer",
                  fontWeight: selectedWorkloadKey === "node-app" ? "600" : "400"
                }}
                onClick={() => switchToWorkload("node-app")}
              >
                Node.js (validation)
              </button>
            </div>
          )}

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setRetry((c) => c + 1)}
          >
            <RefreshIcon size={14} />
            <span>Reload Frame</span>
          </button>

          <a
            href={directUrl}
            target="_blank"
            rel="noreferrer"
            className="btn btn-primary"
          >
            <span>Open in Grafana</span>
            <ExternalLinkIcon size={13} />
          </a>
        </div>
      </div>

      {/* Main Embedded Dashboard Card */}
      <div className="saas-card" style={{ padding: "0", overflow: "hidden", display: "flex", flexDirection: "column" }}>
        {/* Toolbar */}
        <div style={{
          padding: "12px 20px",
          borderBottom: "1px solid var(--border-subtle)",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          background: "var(--bg-subtle)",
          flexWrap: "wrap",
          gap: "8px"
        }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span
              className="pulse-dot"
              style={{
                backgroundColor: frameState === "loaded" ? "var(--success)" : frameState === "blocked" ? "var(--danger)" : "var(--warning)",
                color: frameState === "loaded" ? "var(--success)" : frameState === "blocked" ? "var(--danger)" : "var(--warning)"
              }}
            />
            <span style={{ fontSize: "13px", fontWeight: "500", color: "var(--text-main)" }}>
              {frameState === "loaded"
                ? "Universal Dashboard Connected (Port 3000)"
                : frameState === "blocked"
                ? "Connection Unavailable (Port 3000)"
                : "Connecting to Grafana Service..."}
            </span>
          </div>

          <span style={{ fontSize: "12px", color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
            UID: k8sight-universal | Workload: {selectedNamespace}/{selectedDeploymentName}
          </span>
        </div>

        {/* Iframe Viewport */}
        <div style={{ position: "relative", width: "100%", height: "calc(100vh - 220px)", minHeight: "680px", background: "#0b0f19" }}>
          <iframe
            key={`${embedUrl}-${retry}`}
            title="Grafana Universal Telemetry View"
            src={embedUrl}
            style={{ width: "100%", height: "100%", border: "none" }}
            loading="lazy"
            onLoad={() => setFrameState("loaded")}
            onError={() => setFrameState("blocked")}
            referrerPolicy="no-referrer"
          />

          {frameState === "blocked" && (
            <div style={{
              position: "absolute",
              inset: 0,
              background: "rgba(10, 15, 25, 0.94)",
              backdropFilter: "blur(4px)",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              padding: "24px",
              textAlign: "center"
            }}>
              <ShieldAlertIcon size={40} className="text-warning" style={{ color: "var(--warning)", marginBottom: "12px" }} />
              <h3 style={{ fontSize: "18px", color: "#f8fafc", marginBottom: "8px" }}>Grafana Dashboard Not Reachable</h3>
              <p style={{ fontSize: "13px", color: "#94a3b8", maxWidth: "480px", marginBottom: "18px", lineHeight: "1.5" }}>
                Ensure Grafana is running and port-forwarded on port 3000:
                <br />
                <code style={{ display: "inline-block", marginTop: "6px" }}>kubectl port-forward svc/grafana 3000:3000</code>
              </p>
              <div style={{ display: "flex", gap: "10px" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setRetry((c) => c + 1)}
                >
                  Retry Connection
                </button>
                <a
                  href={directUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="btn btn-primary"
                >
                  Open in New Tab &nearr;
                </a>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
