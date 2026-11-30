# K8sight — Operational Requirements Requiring a Live Kubernetes Cluster

This document tracks items in the K8sight research repository that cannot be completed in an offline development environment and require access to a live Kubernetes cluster with Prometheus, cAdvisor, and active Locust workload generation.

---

## 1. Uncensored CPU Benchmark Collection (Phase 2 Follow-Up)

- **Context**: The existing 37 benchmark runs in `dataset_schema_v1` were conducted under a static 500m CPU limit. Under stress load, containers experienced an average CFS throttled period ratio of **83.24%** (min 54.95%, max 96.54%), which flattened peak CPU consumption at 500m.
- **Requirement**: Execution of the uncensored collection plan (`tools/uncensored_collection_plan.md` and `experiment_kit/uncensored_experiment_config.json`).
- **Cluster Prerequisites**:
  - Minimum 4 physical/virtual CPU cores allocatable on worker nodes.
  - Deployment manifest updated to `cpu_limit: 2000m` (or limit removed entirely).
  - Active Prometheus and cAdvisor scraping `container_cpu_usage_seconds_total` and CFS throttling counters at 15s cadence.
  - Headless Locust runner executing 5 patterns (`stable`, `increasing`, `periodic`, `spike`, `random_spike`) across 5 repetitions each.
- **Expected Artifact**: `dataset_schema_v2_uncensored/` with uncensored CPU dynamics free from CFS ceiling truncation.

---

## 2. Live Robusta KRR & Kubernetes VPA Concurrent Execution

- **Context**: Existing comparisons evaluate historical artifacts (`reports/krr/krr-php-apache-summary.json` from 2026-10-13 and `reports/vpa/php-apache-vpa.json` from 2026-10-27) or offline mathematical estimates over 5-minute active windows.
- **Requirement**: Concurrent in-cluster execution of official CLI tools alongside active load tests.
- **Cluster Prerequisites**:
  - Live Robusta KRR v1.29.0 container running with direct Prometheus TSDB access over $\ge 3\text{h}$ of active workload history.
  - Active Kubernetes VPA Recommender operating concurrently during the 5-minute active Locust benchmark phase (rather than across 14 days of quiescent idle state).
- **Validation Target**: Measure runtime differences between Prometheus `quantile_over_time` subqueries and discrete trace percentiles.

---

## 3. Node.js Cross-Stack Workload Validation & Closed-Loop Control

- **Context**: The Node.js workload (`validation/node-app`) was evaluated across 5 short Locust traces (~105s–120s active duration), yielding only 4 canonical evaluation windows. Out-of-distribution classification accuracy was 25% (1/4), and recommendations remain strictly advisory.
- **Requirement**: Full-scale multi-run benchmark campaign for Node.js.
- **Cluster Prerequisites**:
  - Node.js deployment running in namespace `validation`.
  - Extended 300s–600s Locust active load phases yielding $\ge 20$ feature windows per pattern.
  - Dynamic closed-loop right-sizing evaluation (testing whether proposed $210\text{m}\text{--}280\text{m}$ allocations alleviate measured 35.8%–70.3% CFS throttling without inducing OOM kills or node resource starvation).

---

## 4. Integration Test Suite Execution (`@pytest.mark.integration`)

- **Context**: 37 integration tests are deselected during offline runs via `pytest.ini` (`-m "not integration"`) to prevent hangs when connecting to live backend endpoints.
- **Requirement**: End-to-end integration test execution.
- **Prerequisites**:
  - Live FastAPI backend running on `http://127.0.0.1:8000` with active cluster discovery.
  - Live Grafana instance on `http://127.0.0.1:3000` with provisioned universal dashboard `k8sight-universal-workload-monitoring.json`.
  - Execution command: `pytest -m integration`.
