import React, { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useTheme } from "../context/ThemeContext";
import { useWorkload } from "../context/WorkloadContext";
import {
  DashboardIcon,
  ServerIcon,
  IntelligenceIcon,
  RecommendationsIcon,
  ComparisonIcon,
  GrafanaIcon,
  SettingsIcon,
  SunIcon,
  MoonIcon,
  ExternalLinkIcon,
} from "../components/Icons";
import { GRAFANA_URL } from "../services/api";
import "../styles/layout.css";
import "../styles/saas-ui.css";

const NAV_ITEMS = [
  { path: "/", label: "Dashboard", icon: DashboardIcon, end: true },
  { path: "/workloads", label: "Workloads", icon: ServerIcon },
  { path: "/intelligence", label: "Workload Intelligence", icon: IntelligenceIcon },
  { path: "/recommendations", label: "Recommendations", icon: RecommendationsIcon },
  { path: "/comparison", label: "Comparison", icon: ComparisonIcon },
  { path: "/grafana", label: "Grafana", icon: GrafanaIcon },
  { path: "/settings", label: "Settings", icon: SettingsIcon },
];

export default function MainLayout() {
  const { theme, toggleTheme } = useTheme();
  const {
    selectedNamespace,
    selectedDeploymentName,
    selectedContainer,
    availableContainers,
    isContainerSelectionRequired,
    selectedWorkload,
    selectedWorkloadKey,
    switchToWorkload,
    isReferenceWorkload,
    clusterStatus,
    discovery,
  } = useWorkload();
  const location = useLocation();

  // Determine current page title
  const currentNav = NAV_ITEMS.find((item) =>
    item.end ? location.pathname === item.path : location.pathname.startsWith(item.path)
  );
  const pageTitle = currentNav ? currentNav.label : "K8sight Platform";

  const clusterContext = discovery?.cluster?.context || "desktop-control-plane";
  const containerLabel = selectedContainer
    ? selectedContainer
    : isContainerSelectionRequired
    ? "Select Container"
    : availableContainers[0] || "hpa-example";

  return (
    <div className="app-shell">
      {/* SaaS Sidebar */}
      <aside className="app-sidebar">
        <div className="sidebar-header">
          <NavLink to="/" className="brand-link" aria-label="K8sight Dashboard">
            <div className="brand-badge">K8</div>
            <div className="brand-info">
              <span className="brand-title">K8SIGHT</span>
              <span className="brand-subtitle">Workload Intelligence</span>
            </div>
          </NavLink>
        </div>

        <nav className="sidebar-nav" aria-label="Main Navigation">
          <div className="nav-section-label">Platform</div>
          {NAV_ITEMS.map((item) => {
            const IconComponent = item.icon;
            return (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.end}
                className={({ isActive }) =>
                  `sidebar-nav-item${isActive ? " active" : ""}`
                }
              >
                <IconComponent size={18} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          {/* Live cluster indicator */}
          <div className="cluster-status-card">
            <div className="cluster-status-header">
              <span className="cluster-name">{clusterContext}</span>
              <span className={`badge ${clusterStatus.connected ? "badge-success" : "badge-danger"}`}>
                {clusterStatus.connected && <span className="pulse-dot" />} {clusterStatus.connected ? "Live" : "Offline"}
              </span>
            </div>
            <div className="cluster-workload-hint">
              Workload: <strong>{selectedDeploymentName || "php-apache"}</strong>
              <span style={{ color: "var(--text-dim)", fontSize: "11px" }}> ({selectedNamespace})</span>
            </div>
          </div>

          {/* Theme Switcher Button */}
          <button
            type="button"
            className="theme-toggle-btn"
            onClick={toggleTheme}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              {theme === "dark" ? <SunIcon size={16} /> : <MoonIcon size={16} />}
              <span>{theme === "dark" ? "Light Mode" : "Dark Mode"}</span>
            </div>
            <span style={{ fontSize: "11px", color: "var(--text-dim)" }}>
              {theme === "dark" ? "☀️" : "🌙"}
            </span>
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="app-main">
        {/* Top Header Bar */}
        <header className="app-topbar">
          <div className="topbar-left">
            <h1 className="page-title-crumb">{pageTitle}</h1>
          </div>

          <div className="topbar-right">
            {/* Global Workload Selector */}
            <div className="workload-segmented-control" role="group" aria-label="Select active workload">
              <button
                type="button"
                className={`workload-seg-btn ${selectedWorkloadKey === "php-apache" ? "active" : ""}`}
                onClick={() => switchToWorkload("php-apache")}
                title="Switch to PHP-Apache Reference Workload (default)"
              >
                PHP-Apache
              </button>
              <button
                type="button"
                className={`workload-seg-btn ${selectedWorkloadKey === "node-app" ? "active" : ""}`}
                onClick={() => switchToWorkload("node-app")}
                title="Switch to Node.js Validation Workload (validation/node-app)"
              >
                Node.js
              </button>
            </div>

            <NavLink
              to="/workloads"
              className="workload-chip"
              title="Click to view and switch workloads in Workload Discovery"
              style={{ textDecoration: "none", cursor: "pointer" }}
            >
              <span>Target:</span>
              <strong>{selectedDeploymentName || "php-apache"}</strong>
              <span style={{ color: "var(--text-dim)" }}>/</span>
              <span style={{ fontStyle: isContainerSelectionRequired ? "italic" : "normal", color: isContainerSelectionRequired ? "var(--warning)" : "inherit" }}>
                {containerLabel}
              </span>
              <span
                className={`badge ${isReferenceWorkload ? "badge-success" : "badge-primary"}`}
                style={{ padding: "2px 6px", fontSize: "11px" }}
              >
                {isReferenceWorkload ? "Validated Reference" : "Unvalidated Candidate"}
              </span>
            </NavLink>
          </div>
        </header>

        {/* Page Body */}
        <main className="page-container">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
