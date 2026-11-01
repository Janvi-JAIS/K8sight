import React, { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useTheme } from "../context/ThemeContext";
import {
  DashboardIcon,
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
  { path: "/intelligence", label: "Workload Intelligence", icon: IntelligenceIcon },
  { path: "/recommendations", label: "Recommendations", icon: RecommendationsIcon },
  { path: "/comparison", label: "Comparison", icon: ComparisonIcon },
  { path: "/grafana", label: "Grafana", icon: GrafanaIcon },
  { path: "/settings", label: "Settings", icon: SettingsIcon },
];

export default function MainLayout() {
  const { theme, toggleTheme } = useTheme();
  const location = useLocation();

  // Determine current page title
  const currentNav = NAV_ITEMS.find((item) =>
    item.end ? location.pathname === item.path : location.pathname.startsWith(item.path)
  );
  const pageTitle = currentNav ? currentNav.label : "K8sight Platform";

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
              <span className="cluster-name">desktop-control-plane</span>
              <span className="badge badge-success">
                <span className="pulse-dot" /> Live
              </span>
            </div>
            <div className="cluster-workload-hint">
              Workload: <strong>php-apache</strong>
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
            <div className="workload-chip">
              <span>Target:</span>
              <strong>php-apache</strong>
              <span style={{ color: "var(--text-dim)" }}>/</span>
              <span>hpa-example</span>
              <span className="badge badge-success" style={{ padding: "2px 6px", fontSize: "11px" }}>
                Running
              </span>
            </div>

            <a
              href={GRAFANA_URL}
              target="_blank"
              rel="noreferrer"
              className="topbar-btn"
              title="Open Grafana Dashboards"
            >
              <span>Grafana :3000</span>
              <ExternalLinkIcon size={12} />
            </a>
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
