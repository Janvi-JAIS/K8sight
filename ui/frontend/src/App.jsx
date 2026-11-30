import React from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import MainLayout from "./layouts/MainLayout";
import { WorkloadProvider } from "./context/WorkloadContext";

// Primary SaaS Pages
import DashboardPage from "./pages/DashboardPage";
import WorkloadsPage from "./pages/WorkloadsPage";
import WorkloadIntelligencePage from "./pages/WorkloadIntelligencePage";
import RecommendationsPage from "./pages/RecommendationsPage";
import ComparisonPage from "./pages/ComparisonPage";
import GrafanaPage from "./pages/GrafanaPage";
import SettingsPage from "./pages/SettingsPage";

// Preserved internal components for legacy compatibility
import Cluster from "./pages/Cluster";
import Workloads from "./pages/Workloads";
import Monitoring from "./pages/Monitoring";
import Dataset from "./pages/Dataset";
import MlAnalysis from "./pages/MlAnalysis";
import RightSizing from "./pages/RightSizing";
import Overview from "./pages/Overview";
import System from "./pages/System";

export default function App() {
  return (
    <BrowserRouter>
      <WorkloadProvider>
        <Routes>
          <Route element={<MainLayout />}>
            {/* Primary SaaS Navigation */}
            <Route path="/" element={<DashboardPage />} />
            <Route path="/workloads" element={<WorkloadsPage />} />
            <Route path="/intelligence" element={<WorkloadIntelligencePage />} />
            <Route path="/recommendations" element={<RecommendationsPage />} />
            <Route path="/comparison" element={<ComparisonPage />} />
            <Route path="/grafana" element={<GrafanaPage />} />
            <Route path="/settings" element={<SettingsPage />} />

            {/* Canonical aliases */}
            <Route path="/dashboard" element={<Navigate to="/" replace />} />
            <Route path="/workload-intelligence" element={<Navigate to="/intelligence" replace />} />

            {/* Preserved internal routes */}
            <Route path="/cluster" element={<Cluster />} />
            <Route path="/workload-patterns" element={<Workloads />} />
            <Route path="/monitoring" element={<Monitoring />} />
            <Route path="/dataset" element={<Dataset />} />
            <Route path="/ml-analysis" element={<MlAnalysis />} />
            <Route path="/right-sizing" element={<RightSizing />} />
            <Route path="/status" element={<Overview />} />
            <Route path="/system" element={<System />} />

            {/* Catch-all redirect */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </WorkloadProvider>
    </BrowserRouter>
  );
}
