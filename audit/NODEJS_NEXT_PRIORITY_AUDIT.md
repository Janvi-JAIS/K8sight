# K8sight — Node.js Architectural Closure Review & Next Priority Audit

**Document Date:** November 27, 2026  
**Auditor:** Antigravity Autonomous Agent (Google DeepMind)  
**Target Workload:** `validation` / `node-app` (Container: `node-server`, Node.js 24 Alpine)  
**Reference Workload (Frozen):** `default` / `php-apache` (Container: `hpa-example`)  
**Status:** **`READ-ONLY CLOSURE REVIEW COMPLETE — PENDING IMPLEMENTATION APPROVAL`**

---

## 1. Executive Summary & Review Scope

This audit performs a strict, read-only architectural closure review of the Node.js workload implementation following the completion of the Node.js multi-baseline comparison (documented in [`NODEJS_COMPARISON_COMPLETION_REPORT.md`](file:///home/janvee/k8sight-locust/NODEJS_COMPARISON_COMPLETION_REPORT.md)). 

Every core architectural component of the Node.js workload pipeline has been inspected against live cluster telemetry, generated reports, backend API endpoints, and historical research reports. Each component is strictly classified into one of four categories:
1. **Implemented and independently validated**
2. **Implemented but not independently validated**
3. **Partially implemented**
4. **Missing**

All classifications provide exact file paths, automated test execution outputs, cluster status dumps, and cross-referenced report findings.

---

## 2. Component Inventory & Rigorous Classification Matrix

| Component Identifier | Component Name | Architectural Classification | Key Evidence & Test Status |
| :--- | :--- | :---: | :--- |
| **COMP-A** | Kubernetes Workload & Runtime Infrastructure | **Implemented and independently validated** | Pod running 1/1 in `validation`; 0% HTTP dropouts across 5 benchmark runs. |
| **COMP-B** | Prometheus Telemetry Capture & Raw Scraping | **Implemented and independently validated** | cAdvisor scraping CPU, memory, and raw CFS throttling counters at 15s cadence. |
| **COMP-C** | Multi-Baseline Comparison Engine (4-way) | **Implemented and independently validated** | Live API `/api/rightsizing/baselines` serves all 4 systems; 9/9 checks pass in `test_phase25_step2_comparison.py`. |
| **COMP-D** | Right-Sizing Safety Governance (Change 1) | **Implemented and independently validated** | Reduction authority blocked for unvalidated workloads (`Keep`); 6/6 tests pass in `test_safety_corrections.py`. |
| **COMP-E** | CPU Forecasting for Node.js Telemetry | **Implemented but not independently validated** | Ridge walk-forward model executes on live Node.js telemetry, but was trained and tested solely on PHP-Apache data. |
| **COMP-F** | Cross-Workload Workload Classification (RF V2) | **Partially implemented** | Runs live in backend, but fails cross-workload generalization (25% canonical accuracy; 100% idle misclassification). |
| **COMP-G** | Derived 60s Throttling Ratio (`schema_integration.py`) | **Partially implemented** | Raw counters intact, but rolling 60s ratio bypassed in `observations.csv` due to unpopulated `pod_uid`/`container_id`. |
| **COMP-H** | Empirical Closed-Loop Right-Sizing (Path B) | **Missing** | Sizing recommendations remain theoretical/advisory; closed-loop remediation under load has never been tested. |

---

## 3. Detailed Component Findings & Evidence

### COMP-A: Kubernetes Workload & Runtime Infrastructure
- **Classification:** **`Implemented and independently validated`**
- **Exact File Paths:**
  - Deployment & Service Manifest: [`workloads/node-app/node-app.yaml`](file:///home/janvee/k8sight-locust/workloads/node-app/node-app.yaml)
  - Application Code: [`workloads/node-app/server.js`](file:///home/janvee/k8sight-locust/workloads/node-app/server.js)
- **Live Cluster Evidence:**
  - Namespace: `validation`
  - Pod: `node-app-7764655677-7pd9t` (Status: `Running`, Restarts: `0`)
  - Configured Limits/Requests: Request `100m` CPU / `64Mi` RAM; Limit `200m` CPU / `128Mi` RAM.
  - Endpoints: `/health` (liveness/readiness probes) and `/cpu-work?duration=0.05` (synchronous CPU burner).
- **Test Results & Verification:**
  - Verified across 5 Locust runs with 0 HTTP connection drops, zero 5xx errors, and 0.0% failure rate in `locust_failures.csv`.
  - Documented in [`NODEJS_VALIDATION_CLOSURE_REPORT.md#L45-L53`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/NODEJS_VALIDATION_CLOSURE_REPORT.md#L45-L53).

---

### COMP-B: Prometheus Telemetry Capture & Raw Scraping
- **Classification:** **`Implemented and independently validated`**
- **Exact File Paths:**
  - Raw Scrapes: `run_records/node-*/prometheus_raw/`
  - Validated Run Traces: [`dataset_schema_v1/validated_runs_phase26/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/)
  - Telemetry Reconciliation: [`nodejs_validation_completion/cfs_throttling_reconciliation.md`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/cfs_throttling_reconciliation.md)
- **Live Cluster Evidence:**
  - Prometheus v3.8.0 listening on `http://127.0.0.1:9090` (and `http://host.docker.internal:9090`).
  - Active cAdvisor container scraping at 15-second intervals.
  - Raw cumulative counters (`container_cpu_usage_seconds_total`, `container_memory_working_set_bytes`, `container_cpu_cfs_throttled_periods_total`, `container_cpu_cfs_periods_total`) are continuously captured.
- **Test Results & Verification:**
  - Reconciliation audit resolved historical "zero throttling" disputes and confirmed physical Linux CFS throttling between **35.8% and 70.3%** under the 200m limit during active load.

---

### COMP-C: Multi-Baseline Comparison Engine (4-Way)
- **Classification:** **`Implemented and independently validated`**
- **Exact File Paths:**
  - In-Cluster VPA Manifest: [`workloads/node-app/vpa.yaml`](file:///home/janvee/k8sight-locust/workloads/node-app/vpa.yaml)
  - Robusta KRR Scan Report: [`reports/krr/krr-live-scan-validation-20261126T211133Z.json`](file:///home/janvee/k8sight-locust/reports/krr/krr-live-scan-validation-20261126T211133Z.json)
  - Backend Comparison Pipeline: [`ui/backend/comparison_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/comparison_pipeline.py)
  - Completion Report: [`NODEJS_COMPARISON_COMPLETION_REPORT.md`](file:///home/janvee/k8sight-locust/NODEJS_COMPARISON_COMPLETION_REPORT.md)
  - Integration Test Suite: [`test_phase25_step2_comparison.py`](file:///home/janvee/k8sight-locust/test_phase25_step2_comparison.py)
- **Live Cluster Evidence:**
  - `node-app-vpa` active in namespace `validation` with `updateMode: Off`. Recommendation condition `RecommendationProvided: True` with Target: `cpu: 25m`, `memory: 250Mi`.
  - Robusta KRR scan report generated via container `krr:v1.29.0` with freshness `current` (`< 5 min old`). Recommendations: `cpu_request: 10m`, `mem_request: 100Mi`.
  - API endpoint `GET /api/rightsizing/baselines?namespace=validation&deployment=node-app&container=node-server` returns `available: true` for all 4 systems:
    1. Static baseline: `100.0m` / `200.0m` CPU, `64.0Mi` / `128.0Mi` RAM.
    2. Kubernetes VPA: `25.0m` CPU, `250.0Mi` RAM (`updateMode: Off`).
    3. Robusta KRR: `10.0m` CPU, `100.0Mi` RAM (`SimpleStrategy`).
    4. K8sight Engine: `10.0m` / `20.0m` CPU, `45.0Mi` / `55.0Mi` RAM, `Keep` (Reduction Advisory Only).
- **Test Results & Verification:**
  - `python3 test_phase25_step2_comparison.py` ran against live cluster/API: **9/9 tests passed (100%)**.

---

### COMP-D: Right-Sizing Safety Governance (Change 1)
- **Classification:** **`Implemented and independently validated`**
- **Exact File Paths:**
  - Core Sizing Engine: [`right_sizing_engine.py`](file:///home/janvee/k8sight-locust/right_sizing_engine.py)
  - Safety Test Suite: [`test_safety_corrections.py`](file:///home/janvee/k8sight-locust/test_safety_corrections.py)
- **Implemented Mechanism:**
  - Hybrid Architecture Rule: When `validation_status == "unvalidated_workload_type"`, any candidate `Reduce` is strictly prohibited from mutating the actionable decision:
    - `action` is forced to `Keep`.
    - `cpu_action` and `mem_action` are forced to `Keep`.
    - `candidate_action`, `cpu_candidate_action`, and `mem_candidate_action` record `Reduce`.
    - `reduction_advisory_only` is set to `True`.
    - Numerical recommendations remain fully visible for transparency.
    - `action_reason` explicitly warns that candidate reductions are advisory only.
- **Test Results & Verification:**
  - `pytest test_safety_corrections.py`: **6/6 tests passed (100% in 17.22s)**.
  - Verified that PHP-Apache's validated `Reduce` authority is completely preserved, while Node.js downscaling is blocked.

---

### COMP-E: CPU Forecasting for Node.js Telemetry
- **Classification:** **`Implemented but not independently validated`**
- **Exact File Paths:**
  - Forecaster Engine: [`forecast_workload.py`](file:///home/janvee/k8sight-locust/forecast_workload.py)
  - Live Forecaster Service: [`ui/backend/live_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/live_pipeline.py)
  - Frozen Benchmark Model: `forecast_output_v1/` and `forecast_output_v2/`
  - Training Manifest: [`forecast_output_v2/metrics.json`](file:///home/janvee/k8sight-locust/forecast_output_v2/metrics.json)
- **Validation Gap & Limitations:**
  - The walk-forward Ridge model executes without code error on live Node.js telemetry and produces valid 60s horizon arrays (`step=15s`).
  - However, the underlying model was trained exclusively on 27 PHP-Apache runs and tested on 10 held-out PHP-Apache runs (`forecast_output_v2/metrics.json`).
  - Zero dedicated Node.js forecaster models exist.
  - No benchmark evaluation has been conducted on a held-out Node.js test dataset against a naive persistence baseline.

---

### COMP-F: Cross-Workload Workload Classification (Random Forest V2)
- **Classification:** **`Partially implemented`** *(Fails cross-workload domain transfer)*
- **Exact File Paths:**
  - Classifier Model: `classifier_output_v2/workload_classifier.joblib`
  - Cross-Workload Diagnostic: [`nodejs_validation_completion/classification_diagnostic.md`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/classification_diagnostic.md)
  - Evaluation Metrics: [`classifier_eval_phase26_node/metrics.json`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/metrics.json)
- **Validation Gap & Measured Failures:**
  - The classifier runs live in `live_pipeline.py` and produces window classifications.
  - However, empirical evaluation revealed severe out-of-distribution breakdown due to single-threaded V8 event loop mechanics and compact memory footprints:
    - **Canonical validation accuracy:** **25.0%** (only 1 of 4 windows correct).
    - **Quarantined safety accuracy:** **0.0%** (0 of 3 windows correct).
    - **Overall accuracy:** **14.3%** (1 of 7 windows correct).
    - **Confidence deficit:** Class probabilities were $\le 0.45$ across all windows (below the 0.60 confidence threshold).
    - **Live diagnostic defect:** Produced 34/34 `increasing` window votes during near-idle runtime.
  - Status: Implemented in runtime code, but demonstrably unvalidated and unsafe for autonomous decision-making.

---

### COMP-G: Derived 60s Throttling Ratio Calculation (`schema_integration.py`)
- **Classification:** **`Partially implemented`**
- **Exact File Paths:**
  - Telemetry Processor: [`experiment_kit/collector/schema_integration.py#L628-L635`](file:///home/janvee/k8sight-locust/experiment_kit/collector/schema_integration.py#L628-L635)
  - Telemetry Traces: [`dataset_schema_v1/validated_runs_phase26/node-*/observations.csv`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/)
- **Validation Gap & Code Defect:**
  - Raw CFS cumulative throttling counters (`container_cpu_cfs_throttled_periods_total`) are faithfully scraped by cAdvisor.
  - However, in `schema_integration.py`, rolling counter calculations mandate non-null values for `("pod", "pod_uid", "container", "container_id")`.
  - Because the lightweight scraper did not resolve `pod_uid` from the Kubernetes API or parse `container_id` from the cgroup scope path, both fields were left as empty strings in `observations.csv`.
  - Consequently, lines 628–635 bypass calculation, leaving `throttled_period_ratio_1m` as `null` in `observations.csv`.

---

### COMP-H: Node.js-Specific Empirical Right-Sizing & Closed-Loop Validation
- **Classification:** **`Missing`**
- **Exact File Paths:**
  - Execution Plan (Pending Approval): [`nodejs_validation_completion/NODEJS_PATH_B_EXECUTION_PLAN.md`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/NODEJS_PATH_B_EXECUTION_PLAN.md)
- **Validation Gap:**
  - Current Node.js sizing recommendations are purely passive statistical observations clamped by safety policy (`action: Keep`).
  - Closed-loop right-sizing validation—meaning applying the recommended CPU/memory requests and limits to `node-app`, re-executing controlled Locust stress tests, and verifying empirical reduction of CFS throttling to $< 5\%$ with zero OOM events—has **never been executed**.
  - All requirements are fully defined in the revised `NODEJS_PATH_B_EXECUTION_PLAN.md`, but awaiting explicit user approval before execution.

---

## 4. Identification of the Single Most Important Remaining Node.js Task

### The Single Most Important Remaining Task:
> **Execute Path B Track 1, Step 1: Collector Scraper Metadata Resolution in [`experiment_kit/collector/schema_integration.py`](file:///home/janvee/k8sight-locust/experiment_kit/collector/schema_integration.py).**

### Rigorous Justification:
1. **Root Blocker for All Empirical Validation:**  
   Before any new Locust benchmarks can be executed to train a dedicated Node.js model or to validate right-sizing decisions, the telemetry collector must accurately compute the primary safety metric: `throttled_period_ratio_1m`. Currently, lines 628–635 of `schema_integration.py` discard this calculation because `pod_uid` and `container_id` are empty strings.
2. **Prerequisite to Throttling Remediation Proof:**  
   The core research claim of right-sizing is that resizing eliminates CFS throttling. If `throttled_period_ratio_1m` remains `null`, neither offline evaluation nor closed-loop tests can objectively measure whether a recommendation succeeded or failed.
3. **Strict Minimum Scope:**  
   This fix requires only a tiny, targeted update to populate container identifiers from the cgroup path or pod spec during ingestion, without retraining models or modifying application runtime code.
4. **Enables Path B Execution:**  
   Resolving this single defect unblocks the entire experimental chain in `NODEJS_PATH_B_EXECUTION_PLAN.md` (multi-run benchmark generation $\to$ dedicated Node.js model training $\to$ closed-loop validation).

---

## 5. Summary & Request for Direction

- **Current Repository State:** Stable, fully operational, with zero regressions on PHP-Apache reference benchmarks.
- **Node.js Multi-Baseline Comparison:** 100% complete across all 4 systems (Static, VPA, KRR, K8sight).
- **Safety Policy:** Actively protecting Node.js from unauthorized downscaling via `test_safety_corrections.py`.
- **Read-Only Constraint:** Preserved. No code was altered, no benchmarks executed, and no models retrained.

**Awaiting user approval before proceeding with implementation.**
