import React, { useEffect, useState } from "react";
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
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [lastRefreshed, setLastRefreshed] = useState(null);

  const fetchRecommendations = () => {
    if (refreshing) return; // Prevent duplicate concurrent requests
    setRefreshing(true);
    api.liveIntelligence()
      .then((res) => {
        if (res?.available === false) {
          setError(res.reason || "Unable to fetch live recommendation snapshot");
        } else {
          setData(res);
          setError(null);
          setLastRefreshed(new Date().toLocaleTimeString());
        }
      })
      .catch((err) => {
        setError(`Refresh failed: ${err.message}. Retaining previous snapshot.`);
      })
      .finally(() => {
        setLoading(false);
        setRefreshing(false);
      });
  };

  useEffect(() => {
    fetchRecommendations();
  }, []);

  const baseline = data?.static_baseline || {
    cpu_request_mc: 200,
    cpu_limit_mc: 500,
    mem_request_mib: 64,
    mem_limit_mib: 128,
  };

  const rec = data?.recommendation?.recommended || {};
  const action = data?.recommendation?.action || "Evaluating";
  const actionReason = data?.recommendation?.action_reason || "Analyzing telemetry...";
  const safetyWarnings = data?.recommendation?.safety_warnings || [];
  const drivers = data?.recommendation?.drivers || {};

  // Deltas
  const cpuReqDelta = rec.cpu_request_mc ? rec.cpu_request_mc - baseline.cpu_request_mc : null;
  const cpuReqPct = deltaPct(baseline.cpu_request_mc, rec.cpu_request_mc);

  const cpuLimDelta = rec.cpu_limit_mc ? rec.cpu_limit_mc - baseline.cpu_limit_mc : null;
  const cpuLimPct = deltaPct(baseline.cpu_limit_mc, rec.cpu_limit_mc);

  const memReq = rec.memory_request_mib ?? rec.mem_request_mib;
  const memReqDelta = memReq ? memReq - baseline.mem_request_mib : null;
  const memReqPct = deltaPct(baseline.mem_request_mib, memReq);

  const memLim = rec.memory_limit_mib ?? rec.mem_limit_mib;
  const memLimDelta = memLim ? memLim - baseline.mem_limit_mib : null;
  const memLimPct = deltaPct(baseline.mem_limit_mib, memLim);

  return (
    <div className="recommendations-page">
      {/* Page Header with Manual Refresh Controls */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "24px" }}>
        <div>
          <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)" }}>
            Resource Right-Sizing Recommendations
          </h2>
          <p style={{ fontSize: "13px", color: "var(--text-muted)" }}>
            Evidence-based sizing advisory for <strong>php-apache</strong> calculated from active Prometheus telemetry and safety margins.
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
            disabled={refreshing}
          >
            <RefreshIcon size={14} spinning={refreshing} />
            <span>{refreshing ? "Refreshing Snapshot..." : "Refresh Recommendations"}</span>
          </button>
        </div>
      </div>

      {/* Advisory Notice Banner */}
      <div className="saas-alert saas-alert-info">
        <RecommendationsIcon size={18} />
        <div>
          <strong>Operator Advisory Notice:</strong> Recommendations are strictly advisory. K8sight does not automatically apply changes or mutate Kubernetes deployments. Resource adjustments must be reviewed and manually deployed by the cluster administrator.
        </div>
      </div>

      {error && (
        <div className="saas-alert saas-alert-danger">
          <ShieldAlertIcon size={18} />
          <div>{error}</div>
        </div>
      )}

      {loading && !data ? (
        <div className="saas-card" style={{ padding: "40px", textAlign: "center", color: "var(--text-muted)" }}>
          Calculating right-sizing recommendations from live telemetry...
        </div>
      ) : (
        <>
          {/* Action & Policy Summary Banner */}
          <div className="saas-card" style={{ marginBottom: "24px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "14px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
                <span style={{ fontSize: "14px", fontWeight: "600", color: "var(--text-main)" }}>Recommended Action:</span>
                <span
                  className="badge"
                  style={{
                    fontSize: "14px",
                    padding: "4px 12px",
                    fontWeight: "700",
                    background: action === "Increase" ? "var(--danger-subtle)" : action === "Reduce" ? "var(--success-subtle)" : "var(--warning-subtle)",
                    color: action === "Increase" ? "var(--danger)" : action === "Reduce" ? "var(--success)" : "var(--warning)",
                    border: `1px solid ${action === "Increase" ? "var(--danger-border)" : action === "Reduce" ? "var(--success-border)" : "var(--warning-border)"}`,
                  }}
                >
                  {action}
                </span>
              </div>
              <span className="badge badge-neutral">Target: default/php-apache</span>
            </div>

            <p style={{ fontSize: "13px", color: "var(--text-muted)", lineHeight: "1.5", margin: 0 }}>
              <strong>Policy Rationale:</strong> {actionReason}
            </p>

            {safetyWarnings.length > 0 && (
              <div style={{ marginTop: "12px", padding: "10px 14px", background: "var(--warning-subtle)", border: "1px solid var(--warning-border)", borderRadius: "var(--radius-sm)", color: "var(--warning)", fontSize: "12px" }}>
                <strong>Safety Gate Active:</strong> {safetyWarnings.join(" ")}
              </div>
            )}
          </div>

          {/* Sizing Breakdown Cards */}
          <div className="grid-cols-2" style={{ marginBottom: "24px" }}>
            {/* CPU Sizing Card */}
            <div className="saas-card">
              <div className="saas-card-header">
                <h3 className="saas-card-title">
                  <CpuIcon size={18} />
                  CPU Right-Sizing
                </h3>
                <span className="badge badge-primary">Driver: {drivers.cpu_request_driver || "p90"}</span>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px", marginBottom: "16px" }}>
                <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>CPU Request</span>
                  <div style={{ fontSize: "22px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
                    {baseline.cpu_request_mc}m &rarr; {rec.cpu_request_mc ?? "—"}m
                  </div>
                  {cpuReqPct !== null && (
                    <span style={{ fontSize: "12px", fontWeight: "600", color: cpuReqPct > 0 ? "var(--danger)" : "var(--success)" }}>
                      {cpuReqPct > 0 ? `+${cpuReqPct.toFixed(1)}%` : `${cpuReqPct.toFixed(1)}%`} ({cpuReqDelta > 0 ? `+${cpuReqDelta}` : cpuReqDelta}m)
                    </span>
                  )}
                </div>

                <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>CPU Limit</span>
                  <div style={{ fontSize: "22px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
                    {baseline.cpu_limit_mc}m &rarr; {rec.cpu_limit_mc ?? "—"}m
                  </div>
                  {cpuLimPct !== null && (
                    <span style={{ fontSize: "12px", fontWeight: "600", color: cpuLimPct > 0 ? "var(--danger)" : "var(--success)" }}>
                      {cpuLimPct > 0 ? `+${cpuLimPct.toFixed(1)}%` : `${cpuLimPct.toFixed(1)}%`} ({cpuLimDelta > 0 ? `+${cpuLimDelta}` : cpuLimDelta}m)
                    </span>
                  )}
                </div>
              </div>

              <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                Calculated to provide dynamic burst headroom (+15% over P90 request, +30% over P99 limit) avoiding CFS throttling during traffic spikes.
              </div>
            </div>

            {/* Memory Sizing Card */}
            <div className="saas-card">
              <div className="saas-card-header">
                <h3 className="saas-card-title">
                  <ServerIcon size={18} />
                  Memory Right-Sizing
                </h3>
                <span className="badge badge-primary">OOM Headroom: +20%</span>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px", marginBottom: "16px" }}>
                <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>Memory Request</span>
                  <div style={{ fontSize: "22px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
                    {baseline.mem_request_mib}Mi &rarr; {memReq ?? "—"}Mi
                  </div>
                  {memReqPct !== null && (
                    <span style={{ fontSize: "12px", fontWeight: "600", color: memReqPct > 0 ? "var(--danger)" : "var(--success)" }}>
                      {memReqPct > 0 ? `+${memReqPct.toFixed(1)}%` : `${memReqPct.toFixed(1)}%`} ({memReqDelta > 0 ? `+${memReqDelta}` : memReqDelta}Mi)
                    </span>
                  )}
                </div>

                <div style={{ padding: "14px", background: "var(--bg-subtle)", borderRadius: "var(--radius-md)" }}>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)", display: "block" }}>Memory Limit</span>
                  <div style={{ fontSize: "22px", fontWeight: "700", color: "var(--text-main)", marginTop: "4px" }}>
                    {baseline.mem_limit_mib}Mi &rarr; {memLim ?? "—"}Mi
                  </div>
                  {memLimPct !== null && (
                    <span style={{ fontSize: "12px", fontWeight: "600", color: memLimPct > 0 ? "var(--danger)" : "var(--success)" }}>
                      {memLimPct > 0 ? `+${memLimPct.toFixed(1)}%` : `${memLimPct.toFixed(1)}%`} ({memLimDelta > 0 ? `+${memLimDelta}` : memLimDelta}Mi)
                    </span>
                  )}
                </div>
              </div>

              <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                Memory recommendations protect container against Out-Of-Memory (OOM) kills while eliminating idle allocation waste.
              </div>
            </div>
          </div>

          {/* Sizing Comparison Table */}
          <div className="saas-card">
            <div className="saas-card-header">
              <h3 className="saas-card-title">Detailed Resource Delta Table</h3>
              <span className="badge badge-neutral">Advisory Comparison</span>
            </div>

            <div className="saas-table-wrap">
              <table className="saas-table">
                <thead>
                  <tr>
                    <th>Resource Specification</th>
                    <th>Current Allocation</th>
                    <th>K8sight Recommendation</th>
                    <th>Absolute Delta (&Delta;)</th>
                    <th>Percentage Change</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td><strong>CPU Request</strong></td>
                    <td>{baseline.cpu_request_mc}m</td>
                    <td>{rec.cpu_request_mc ?? "—"}m</td>
                    <td>{cpuReqDelta !== null ? `${cpuReqDelta > 0 ? "+" : ""}${cpuReqDelta}m` : "—"}</td>
                    <td>{cpuReqPct !== null ? `${cpuReqPct > 0 ? "+" : ""}${cpuReqPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-primary">Dynamic Headroom</span></td>
                  </tr>
                  <tr>
                    <td><strong>CPU Limit</strong></td>
                    <td>{baseline.cpu_limit_mc}m</td>
                    <td>{rec.cpu_limit_mc ?? "—"}m</td>
                    <td>{cpuLimDelta !== null ? `${cpuLimDelta > 0 ? "+" : ""}${cpuLimDelta}m` : "—"}</td>
                    <td>{cpuLimPct !== null ? `${cpuLimPct > 0 ? "+" : ""}${cpuLimPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-primary">Throttle Guard</span></td>
                  </tr>
                  <tr>
                    <td><strong>Memory Request</strong></td>
                    <td>{baseline.mem_request_mib} MiB</td>
                    <td>{memReq ?? "—"} MiB</td>
                    <td>{memReqDelta !== null ? `${memReqDelta > 0 ? "+" : ""}${memReqDelta} MiB` : "—"}</td>
                    <td>{memReqPct !== null ? `${memReqPct > 0 ? "+" : ""}${memReqPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-success">Guaranteed Working Set</span></td>
                  </tr>
                  <tr>
                    <td><strong>Memory Limit</strong></td>
                    <td>{baseline.mem_limit_mib} MiB</td>
                    <td>{memLim ?? "—"} MiB</td>
                    <td>{memLimDelta !== null ? `${memLimDelta > 0 ? "+" : ""}${memLimDelta} MiB` : "—"}</td>
                    <td>{memLimPct !== null ? `${memLimPct > 0 ? "+" : ""}${memLimPct.toFixed(1)}%` : "—"}</td>
                    <td><span className="badge badge-success">OOM Safety Ceiling</span></td>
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
