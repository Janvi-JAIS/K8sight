import React, { useState, useEffect, useMemo } from "react";
import { GRAFANA_DASHBOARD_URL, GRAFANA_URL } from "../services/api";
import { GrafanaIcon, ExternalLinkIcon, RefreshIcon } from "../components/Icons";

function getEmbedUrl(rawUrl) {
  if (!rawUrl) return "";
  try {
    const url = new URL(rawUrl, window.location.origin);
    if (!url.searchParams.has("kiosk")) {
      url.searchParams.set("kiosk", "1");
    }
    return url.toString();
  } catch {
    if (rawUrl.includes("kiosk")) return rawUrl;
    return `${rawUrl}${rawUrl.includes("?") ? "&" : "?"}kiosk=1`;
  }
}

export default function GrafanaPage() {
  const [frameState, setFrameState] = useState("loading");
  const [retry, setRetry] = useState(0);

  const configured = Boolean(GRAFANA_DASHBOARD_URL || GRAFANA_URL);
  const source = GRAFANA_DASHBOARD_URL || GRAFANA_URL;
  const embedUrl = useMemo(() => getEmbedUrl(source), [source]);

  useEffect(() => {
    if (!configured) return undefined;
    setFrameState("loading");
    const timer = window.setTimeout(
      () => setFrameState((state) => (state === "loading" ? "blocked" : state)),
      9000
    );
    return () => window.clearTimeout(timer);
  }, [configured, embedUrl, retry]);

  return (
    <div className="grafana-page">
      {/* Page Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "20px" }}>
        <div>
          <h2 style={{ fontSize: "20px", fontWeight: "700", color: "var(--text-main)" }}>
            Grafana Telemetry Dashboard
          </h2>
          <p style={{ fontSize: "13px", color: "var(--text-muted)" }}>
            Live cluster telemetry, container CPU utilization, memory footprints, and Locust requests.
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setRetry((c) => c + 1)}
          >
            <RefreshIcon size={14} />
            <span>Reload Frame</span>
          </button>

          <a
            href={source}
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
          background: "var(--bg-subtle)"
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
                ? "Grafana Active (Port 3000)"
                : frameState === "blocked"
                ? "Connection Unavailable (Port 3000)"
                : "Connecting to Grafana Service..."}
            </span>
          </div>

          <span style={{ fontSize: "12px", color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
            http://localhost:3000/d/eg27bfdp9rrb4d/k8sight-monioring
          </span>
        </div>

        {/* Iframe Viewport */}
        <div style={{ position: "relative", width: "100%", height: "calc(100vh - 220px)", minHeight: "650px", background: "#0b0f19" }}>
          <iframe
            key={`${embedUrl}-${retry}`}
            title="Grafana Telemetry View"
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
                  href={source}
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
