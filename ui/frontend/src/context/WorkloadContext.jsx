import React, { createContext, useContext, useEffect, useState, useMemo, useCallback, useRef } from "react";
import { api } from "../services/api";

const WorkloadContext = createContext(null);

const DEFAULT_NAMESPACE = "default";
const DEFAULT_DEPLOYMENT = "php-apache";
const DEFAULT_CONTAINER = "hpa-example";
const STORAGE_KEY = "k8sight-selected-workload";

export function WorkloadProvider({ children }) {
  const [namespaces, setNamespaces] = useState([]);
  const [discovery, setDiscovery] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [clusterStatus, setClusterStatus] = useState({ connected: true, status: "unknown" });

  // Read initial selection from localStorage if available
  const [selectedNamespace, setSelectedNamespace] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.namespace) return parsed.namespace;
      }
    } catch {}
    return DEFAULT_NAMESPACE;
  });

  const [selectedDeploymentName, setSelectedDeploymentName] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.deployment) return parsed.deployment;
      }
    } catch {}
    return DEFAULT_DEPLOYMENT;
  });

  const [selectedContainer, setSelectedContainer] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.container) return parsed.container;
      }
    } catch {}
    return null;
  });

  // Current namespace object from discovery
  const currentNamespaceObj = useMemo(() => {
    if (!discovery?.namespaces) return null;
    return discovery.namespaces.find((ns) => ns.name === selectedNamespace) || null;
  }, [discovery, selectedNamespace]);

  // All deployments in currently selected namespace
  const deploymentsInNamespace = useMemo(() => {
    return currentNamespaceObj?.deployments || [];
  }, [currentNamespaceObj]);

  // Application candidates in currently selected namespace
  const applicationCandidatesInNamespace = useMemo(() => {
    return deploymentsInNamespace.filter((dep) => dep.is_application_candidate);
  }, [deploymentsInNamespace]);

  // Active selected workload (Deployment object)
  const selectedWorkload = useMemo(() => {
    if (!deploymentsInNamespace.length) return null;
    const match = deploymentsInNamespace.find((dep) => dep.name === selectedDeploymentName);
    return match || deploymentsInNamespace[0] || null;
  }, [deploymentsInNamespace, selectedDeploymentName]);

  // Derive valid container names from discovered deployment specification
  const availableContainers = useMemo(() => {
    if (!selectedWorkload) return [];
    const names = new Set();
    if (Array.isArray(selectedWorkload.containers)) {
      for (const c of selectedWorkload.containers) {
        if (c?.name) names.add(c.name);
      }
    }
    if (names.size === 0 && Array.isArray(selectedWorkload.pods)) {
      for (const pod of selectedWorkload.pods) {
        for (const c of pod.containers || []) {
          if (c?.name) names.add(c.name);
        }
      }
    }
    return Array.from(names);
  }, [selectedWorkload]);

  const isMultiContainer = availableContainers.length > 1;
  const isContainerSelectionRequired = isMultiContainer && !selectedContainer;

  // Track previous workload identity to enforce container clearing when workload changes
  const prevDepRef = useRef(selectedDeploymentName);
  const prevNsRef = useRef(selectedNamespace);

  // Synchronize container selection with discovered deployment containers:
  // Rule 1: Single-container deployment: auto-select its only container.
  // Rule 2: Multi-container deployment: require explicit user selection.
  // Rule 4: When workload changes, clear previous container selection.
  // Rule 6: Persist container selection only after validating it against discovered deployment.
  useEffect(() => {
    const workloadChanged =
      prevDepRef.current !== selectedDeploymentName || prevNsRef.current !== selectedNamespace;
    prevDepRef.current = selectedDeploymentName;
    prevNsRef.current = selectedNamespace;

    if (!availableContainers.length) {
      if (selectedDeploymentName === DEFAULT_DEPLOYMENT && selectedNamespace === DEFAULT_NAMESPACE) {
        setSelectedContainer(DEFAULT_CONTAINER);
      } else {
        setSelectedContainer(null);
      }
      return;
    }

    if (availableContainers.length === 1) {
      // Rule 1: Single-container deployment: auto-select its only container
      setSelectedContainer(availableContainers[0]);
    } else {
      // Rule 2 & 4: Multi-container deployment: require explicit user selection
      if (workloadChanged) {
        setSelectedContainer(null);
      } else {
        setSelectedContainer((prev) => (prev && availableContainers.includes(prev) ? prev : null));
      }
    }
  }, [availableContainers, selectedDeploymentName, selectedNamespace]);

  // Workload-specific live telemetry state (Phase 2.4)
  const [selectedTelemetry, setSelectedTelemetry] = useState(null);
  const [telemetryLoading, setTelemetryLoading] = useState(false);
  const [telemetryError, setTelemetryError] = useState(null);

  // Fetch telemetry for currently selected namespace, deployment, and container
  const refreshTelemetry = useCallback(async () => {
    if (!selectedNamespace || !selectedDeploymentName) {
      setSelectedTelemetry(null);
      setTelemetryLoading(false);
      return;
    }
    // Rule 3: For multi-container deployment, until a container is selected, do not call APIs
    if (availableContainers.length > 1 && !selectedContainer) {
      setSelectedTelemetry(null);
      setTelemetryLoading(false);
      return;
    }

    setTelemetryLoading(true);
    try {
      const containerParam = selectedContainer || (availableContainers.length === 1 ? availableContainers[0] : null);
      const res = await api.liveMetrics(600, 15, selectedNamespace, selectedDeploymentName, containerParam);
      if (res?.available === false) {
        setTelemetryError(res.reason || "Telemetry unavailable for this workload");
        setSelectedTelemetry(res);
      } else {
        setSelectedTelemetry(res);
        setTelemetryError(null);
      }
    } catch (err) {
      setTelemetryError(err.message || "Failed to fetch workload telemetry");
      setSelectedTelemetry(null);
    } finally {
      setTelemetryLoading(false);
    }
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, availableContainers]);

  // When selection changes (namespace, deployment, container), IMMEDIATELY clear old telemetry to prevent displaying stale data
  useEffect(() => {
    setSelectedTelemetry(null);
    setTelemetryError(null);
    refreshTelemetry();
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, refreshTelemetry]);

  // Auto-refresh telemetry every 15s to match Prometheus scrape interval
  useEffect(() => {
    const timer = setInterval(() => {
      refreshTelemetry();
    }, 15000);
    return () => clearInterval(timer);
  }, [refreshTelemetry]);

  // Fetch cluster namespaces and full discovery inventory
  const refreshWorkloads = useCallback(async () => {
    setLoading(true);
    try {
      const [nsRes, discRes] = await Promise.all([
        api.clusterNamespaces().catch((err) => ({ error: err.message, connected: false })),
        api.clusterDiscovery().catch((err) => ({ error: err.message, connected: false })),
      ]);

      if (discRes?.connected === false || nsRes?.connected === false) {
        setClusterStatus({
          connected: false,
          status: discRes?.status || nsRes?.status || "disconnected",
        });
        setError(discRes?.error || nsRes?.error || "Kubernetes cluster disconnected");
        setDiscovery(discRes);
        setNamespaces(nsRes?.namespaces || []);
      } else {
        setClusterStatus({ connected: true, status: "connected" });
        setError(null);
        setDiscovery(discRes);
        setNamespaces(nsRes?.namespaces || []);
      }
    } catch (err) {
      setError(err.message || "Failed to discover cluster workloads");
      setClusterStatus({ connected: false, status: "error" });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshWorkloads();
  }, [refreshWorkloads]);

  // Rule 6: Persist valid selection only after validating it against current discovered deployment
  useEffect(() => {
    if (selectedNamespace && selectedDeploymentName) {
      try {
        const payload = { namespace: selectedNamespace, deployment: selectedDeploymentName };
        if (selectedContainer && availableContainers.includes(selectedContainer)) {
          payload.container = selectedContainer;
        }
        localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
      } catch {}
    }
  }, [selectedNamespace, selectedDeploymentName, selectedContainer, availableContainers]);

  // Action: Select namespace (clears previous container & telemetry)
  const selectNamespace = useCallback((nsName) => {
    setSelectedNamespace(nsName);
    setSelectedContainer(null);
    setSelectedTelemetry(null);
    if (discovery?.namespaces) {
      const targetNs = discovery.namespaces.find((n) => n.name === nsName);
      const appCandidates = (targetNs?.deployments || []).filter((d) => d.is_application_candidate);
      if (appCandidates.length > 0) {
        setSelectedDeploymentName(appCandidates[0].name);
      } else if (targetNs?.deployments?.length > 0) {
        setSelectedDeploymentName(targetNs.deployments[0].name);
      } else {
        setSelectedDeploymentName(null);
      }
    }
  }, [discovery]);

  // Action: Select deployment (clears previous container & telemetry)
  const selectDeployment = useCallback((depName) => {
    setSelectedDeploymentName(depName);
    setSelectedContainer(null);
    setSelectedTelemetry(null);
  }, []);

  // Action: Select container
  const selectContainer = useCallback((cName) => {
    if (availableContainers.includes(cName)) {
      setSelectedContainer(cName);
    }
  }, [availableContainers]);

  // Action: Reset to reference workload
  const resetToReferenceWorkload = useCallback(() => {
    setSelectedNamespace(DEFAULT_NAMESPACE);
    setSelectedDeploymentName(DEFAULT_DEPLOYMENT);
    setSelectedContainer(DEFAULT_CONTAINER);
    setSelectedTelemetry(null);
  }, []);

  // Action: Switch between primary reference workload and validation workload
  const switchToWorkload = useCallback((key) => {
    if (key === "node-app") {
      setSelectedNamespace("validation");
      setSelectedDeploymentName("node-app");
      setSelectedContainer("node-server");
      setSelectedTelemetry(null);
    } else {
      setSelectedNamespace(DEFAULT_NAMESPACE);
      setSelectedDeploymentName(DEFAULT_DEPLOYMENT);
      setSelectedContainer(DEFAULT_CONTAINER);
      setSelectedTelemetry(null);
    }
  }, []);

  const selectedWorkloadKey =
    selectedDeploymentName === "node-app" && selectedNamespace === "validation"
      ? "node-app"
      : "php-apache";

  const isReferenceWorkload = selectedWorkload?.name === DEFAULT_DEPLOYMENT && selectedNamespace === DEFAULT_NAMESPACE;

  const value = {
    namespaces,
    discovery,
    loading,
    error,
    clusterStatus,
    selectedNamespace,
    selectedDeploymentName,
    selectedContainer,
    availableContainers,
    isMultiContainer,
    isContainerSelectionRequired,
    selectedWorkload,
    selectedWorkloadKey,
    currentNamespaceObj,
    deploymentsInNamespace,
    applicationCandidatesInNamespace,
    isReferenceWorkload,
    selectedTelemetry,
    telemetryLoading,
    telemetryError,
    refreshTelemetry,
    selectNamespace,
    selectDeployment,
    selectContainer,
    resetToReferenceWorkload,
    switchToWorkload,
    refreshWorkloads,
  };

  return <WorkloadContext.Provider value={value}>{children}</WorkloadContext.Provider>;
}

export function useWorkload() {
  const context = useContext(WorkloadContext);
  if (!context) {
    throw new Error("useWorkload must be used within a WorkloadProvider");
  }
  return context;
}
