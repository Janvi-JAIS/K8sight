import React, { useEffect, useState } from "react";
import { api } from "../services/api";
import { useTheme } from "../context/ThemeContext";
import { useWorkload } from "../context/WorkloadContext";
import {
  SettingsIcon,
  SunIcon,
  MoonIcon,
  ServerIcon,
  CpuIcon,
  ShieldAlertIcon,
} from "../components/Icons";

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const {
    selectedNamespace,
    selectedDeploymentName,
    selectedContainer,
    isReferenceWorkload,
  } = useWorkload();
  const [clusterInfo, setClusterInfo] = useState(null);
  const [systemInfo, setSystemInfo] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([api.cluster(), api.system()])
      .then(([c, s]) => {
        setClusterInfo(c);
        setSystemInfo(s);
      })
      .catch((err) => console.error("Settings load error:", err))
      .finally(() => setLoading(false));
  }, []);

  const workload = clusterInfo?.target_workload || {
    name: "php-apache",
    namespace: "default",
    pod_name: "php-apache-85668bb794-z45cl",
    pod_status: "Running",
    cpu_request_mc: 200,
    cpu_limit_mc: 500,
    memory_request_mib: 64,
    memory_limit_mib: 128,
  };

  return (
    <div className="settings-page">
      {/* Page Header */}
      <div style={{ marginBottom: "24px" }}>
        <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)" }}>
          Platform Settings & Infrastructure
        </h2>
        <p style={{ fontSize: "13px", color: "var(--text-muted)" }}>
          Target workload configuration, infrastructure connectivity, and visual preferences.
        </p>
      </div>

      <div className="grid-cols-2">
        {/* Appearance Card */}
        <div className="saas-card">
          <div className="saas-card-header">
            <h3 className="saas-card-title">
              <SunIcon size={18} />
              Visual Appearance
            </h3>
            <span className="badge badge-primary">Active: {theme === "dark" ? "Dark Theme" : "Light Theme"}</span>
          </div>

          <p style={{ fontSize: "13px", color: "var(--text-muted)", marginBottom: "18px" }}>
            Select your preferred visual style. Settings are saved locally and synced across sessions.
          </p>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px" }}>
            <div
              onClick={() => setTheme("dark")}
              style={{
                padding: "16px",
                borderRadius: "var(--radius-md)",
                border: `2px solid ${theme === "dark" ? "var(--primary)" : "var(--border-subtle)"}`,
                background: "#090d16",
                color: "#f8fafc",
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
                <strong style={{ fontSize: "14px" }}>Dark Theme</strong>
                <MoonIcon size={16} />
              </div>
              <p style={{ fontSize: "11px", color: "#94a3b8", margin: 0 }}>
                High-contrast dark palette tailored for monitoring environments and low-light operation.
              </p>
            </div>

            <div
              onClick={() => setTheme("light")}
              style={{
                padding: "16px",
                borderRadius: "var(--radius-md)",
                border: `2px solid ${theme === "light" ? "var(--primary)" : "var(--border-subtle)"}`,
                background: "#ffffff",
                color: "#0f172a",
                cursor: "pointer",
                transition: "all 0.15s ease",
                boxShadow: "0 1px 3px rgba(0,0,0,0.1)",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
                <strong style={{ fontSize: "14px" }}>Light Theme</strong>
                <SunIcon size={16} />
              </div>
              <p style={{ fontSize: "11px", color: "#64748b", margin: 0 }}>
                Clean, crisp daytime aesthetic with high readability and accessible contrast tokens.
              </p>
            </div>
          </div>
        </div>

        {/* Target Workload Configuration Card */}
        <div className="saas-card">
          <div className="saas-card-header">
            <h3 className="saas-card-title">
              <ServerIcon size={18} />
              Target Workload Specification
            </h3>
            <span className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`}>
              {isReferenceWorkload ? "Reference Workload" : "Validation Workload"}
            </span>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "12px", fontSize: "13px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", paddingBottom: "8px", borderBottom: "1px solid var(--border-subtle)" }}>
              <span className="text-muted">Workload Name</span>
              <strong>{selectedDeploymentName || workload.name}</strong>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", paddingBottom: "8px", borderBottom: "1px solid var(--border-subtle)" }}>
              <span className="text-muted">Target Container</span>
              <code>{selectedContainer || (isReferenceWorkload ? "hpa-example" : "node-server")}</code>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", paddingBottom: "8px", borderBottom: "1px solid var(--border-subtle)" }}>
              <span className="text-muted">Kubernetes Namespace</span>
              <code>{selectedNamespace || workload.namespace || "default"}</code>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", paddingBottom: "8px", borderBottom: "1px solid var(--border-subtle)" }}>
              <span className="text-muted">Workload Status</span>
              <span className="badge badge-success">Active & Monitored</span>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span className="text-muted">Deployed Resource Limits</span>
              <span>{isReferenceWorkload ? "200m / 500m CPU • 64Mi / 128Mi RAM" : "100m / 200m CPU • 64Mi / 128Mi RAM"}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Connected Services Table */}
      <div className="saas-card" style={{ marginTop: "24px" }}>
        <div className="saas-card-header">
          <h3 className="saas-card-title">
            <CpuIcon size={18} />
            Infrastructure & Integration Endpoints
          </h3>
          <span className="badge badge-neutral">Kubernetes Core Stack</span>
        </div>

        <div className="saas-table-wrap">
          <table className="saas-table">
            <thead>
              <tr>
                <th>Service Component</th>
                <th>Endpoint Address</th>
                <th>Protocol / Type</th>
                <th>Integration Status</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>FastAPI Backend</strong></td>
                <td><code>http://localhost:8000</code></td>
                <td>REST API</td>
                <td><span className="badge badge-success">Connected</span></td>
                <td>Telemetry ingestion, model inference, and right-sizing advisory engine</td>
              </tr>
              <tr>
                <td><strong>Prometheus</strong></td>
                <td><code>http://localhost:9090</code></td>
                <td>HTTP API / PromQL</td>
                <td><span className="badge badge-success">Connected</span></td>
                <td>Scrapes container metrics via <code>rate(container_cpu_usage_seconds_total)</code></td>
              </tr>
              <tr>
                <td><strong>Grafana</strong></td>
                <td><code>http://localhost:3000</code></td>
                <td>Embedded Web UI</td>
                <td><span className="badge badge-success">Connected</span></td>
                <td>Dashboard ID: <code>eg27bfdp9rrb4d</code> (Anonymous Org Viewer enabled)</td>
              </tr>
              <tr>
                <td><strong>Kubernetes API</strong></td>
                <td><code>https://127.0.0.1:59553</code></td>
                <td>kubeconfig / Client</td>
                <td><span className="badge badge-success">Connected</span></td>
                <td>Control plane node: <code>desktop-control-plane</code> (KinD cluster)</td>
              </tr>
              <tr>
                <td><strong>PHP-Apache Workload</strong></td>
                <td><code>http://localhost:8085</code></td>
                <td>HTTP Port 80</td>
                <td><span className="badge badge-success">Active</span></td>
                <td>Target application workload for telemetry collection and right-sizing</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
