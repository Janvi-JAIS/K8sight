# K8sight — Node.js Implementation Audit & Gap Analysis

**Repository:** `/home/janvee/k8sight-locust`  
**Execution Mode:** STRICTLY READ-ONLY AUDIT  
**Date:** November 2026  
**Auditor:** Antigravity (Google DeepMind)

---

## Executive Summary

This document presents a comprehensive, evidence-based audit of the Node.js implementation within the K8sight platform. In accordance with strict audit safety protocols, no application code, machine learning models, Kubernetes clusters, Docker configurations, or UI components were modified.

The K8sight project initially developed and benchmarked an end-to-end autonomous right-sizing and telemetry pipeline targeting a PHP-Apache microservice (`hpa-example` in `default`). Phase 2.6 introduced an independent Node.js validation service (`node-app` in `validation`) designed to test cross-runtime generalization, out-of-distribution (OOD) ML classification, forward CPU forecasting, and right-sizing logic.

Five telemetry runs were executed and archived for the Node.js workload:
1. `node-stable-low-r1-2026111401` (`stable`)
2. `node-increasing-low-r1-20261114` (`increasing`)
3. `node-periodic-low-r1-20261115` (`periodic`)
4. `node-spike-safety8u-r1-20261115` (`spike`, preliminary safety pulse)
5. `node-random-spike-safety8u-r1-20261115` (`random_spike`, preliminary safety pulse)

### Core Audit Findings
1. **Kubernetes Workload:** Complete, self-contained, and compliant. Deployed in namespace `validation` with resource boundaries (100m/200m CPU, 64Mi/128Mi RAM), non-root execution, health probes, and standard library-only code.
2. **Telemetry Ingestion:** Complete and validated. 15-second cadence cAdvisor telemetry collected across all 5 runs with verified source integrity and zero sampling gaps.
3. **ML Classification & OOD Evaluation:** Evaluated with severe limitations. Zero-shot evaluation of the frozen PHP-trained Random Forest V2 model against 3 canonical runs (4 active sliding windows) yielded 25.0% accuracy (1/4 correct). The two safety runs (`spike` and `random_spike`) were quarantined and excluded from evaluation.
4. **Forecasting Compatibility:** Architectural compatibility exists, but offline validation is unexecuted. The multi-run walk-forward evaluation script (`forecast_workload.py`) was never run against Node.js data. Moreover, `forecast_workload.py` enforces a minimum sequence constraint (`MIN_TRAIN + HORIZON = 16` points), which the 120-second active runs (8–9 points) cannot satisfy under active-phase isolation.
5. **Right-Sizing Engine Compatibility:** Partially compatible dynamically; unexecuted offline. The live intelligence pipeline dynamically ingests Node.js manifest baselines, but the offline right-sizing and comparison harnesses (`right_sizing_engine.py`, `compare_right_sizing_baselines.py`) are hardcoded to PHP-Apache training split mappings and reference envelopes. No Robusta KRR or VPA baseline reports exist for `validation/node-app`.
6. **Backend & Frontend Integration:** Backend dynamically discovers `validation/node-app` and exposes workload-aware intelligence endpoints (`/api/workloads/{namespace}/{deployment}/intelligence`). The frontend features a full cluster discovery selector, but offline analytics dashboards (`/ml-analysis`, Pattern Explorer) remain hardcoded to PHP-Apache benchmark artifacts.

---

## Detailed Audit by Area

---

### Area 1: Kubernetes Deployment, Service, and Application

#### 1. Existing Implementation
The Node.js validation workload is defined in a unified Kubernetes manifest and supported by a zero-dependency JavaScript HTTP service:
- **Namespace:** `validation` (isolated from default namespace workloads).
- **Deployment:** `node-app` (1 replica, container `node-server`, base image `node:24-alpine`).
- **Service:** `node-app` (ClusterIP exposing port 80 routing to container targetPort 3000).
- **ConfigMap:** `node-app-code` mounts `server.js` to `/app/server.js`.
- **Application Endpoints:**
  - `GET /`: Root service identity returning metadata, Node.js version, and endpoint sitemap.
  - `GET /health`: Liveness and readiness probe endpoint returning HTTP 200, uptime, and health status.
  - `GET /cpu-work?duration=<seconds>`: Controlled CPU burner endpoint using a synchronous, compute-heavy loop (`Math.sqrt`). Clamped between 50ms (0.05s) and 5000ms (5.0s) for safety.
  - `404`: Clean fallback for unmapped routes.
  - **Graceful Termination:** Listens for `SIGTERM`/`SIGINT`, closes HTTP listener cleanly, with a 5-second forced exit safeguard.

#### 2. Evidence and File Paths
- Manifest: [`workloads/node-app/node-app.yaml`](file:///home/janvee/k8sight-locust/workloads/node-app/node-app.yaml)
- Application Source: [`workloads/node-app/server.js`](file:///home/janvee/k8sight-locust/workloads/node-app/server.js)
- Test Parameterization: [`experiment_kit/tests/test_locust_parameterization.py`](file:///home/janvee/k8sight-locust/experiment_kit/tests/test_locust_parameterization.py#L108-L157)

#### 3. What is Already Working
- Full specification of Deployment, Service, ConfigMap, and Namespace resources.
- Hardened security context: `runAsNonRoot: true`, `runAsUser: 1000`, `runAsGroup: 1000`, `fsGroup: 1000`, `allowPrivilegeEscalation: false`, and `capabilities.drop: ["ALL"]`.
- Active HTTP health probing (`initialDelaySeconds: 5`, `periodSeconds: 10`).
- Configured baseline resource envelope:
  - CPU Request: `100m`, CPU Limit: `200m`
  - Memory Request: `64Mi`, Memory Limit: `128Mi`
- Zero external runtime npm dependencies (`http`, `url` standard libraries only).

#### 4. What is Partially Working
- The application code is mounted via a Kubernetes ConfigMap into a base `node:24-alpine` container rather than built as an immutable, tagged container image. While functional for local validation, it requires the Kubernetes runtime to pull the base image and mount code at runtime.

#### 5. What is Missing
- No HorizontalPodAutoscaler (HPA) or VerticalPodAutoscaler (VPA) custom resource definition manifests exist for `validation/node-app`.
- No standalone Dockerfile is checked into `workloads/node-app/` for hermetic image builds.

#### 6. Sufficiency of Existing Implementation
**Sufficient.** The deployment manifest and application logic are completely sufficient for all validation, telemetry ingestion, and right-sizing analysis tasks.

---

### Area 2: All Five Existing Node.js Run Manifests and Observations

#### 1. Existing Implementation
Five end-to-end experiment runs were conducted against `validation/node-app` using the `experiment_kit` framework. Each run generated raw Locust logs, Prometheus scrape archives, an execution manifest (`manifest.json`), and validated observation timeseries (`observations.csv`).

#### 2. Evidence and File Paths
- **Raw Run Records:**
  - [`run_records/node-stable-low-r1-2026111401`](file:///home/janvee/k8sight-locust/run_records/node-stable-low-r1-2026111401)
  - [`run_records/node-increasing-low-r1-20261114`](file:///home/janvee/k8sight-locust/run_records/node-increasing-low-r1-20261114)
  - [`run_records/node-periodic-low-r1-20261115`](file:///home/janvee/k8sight-locust/run_records/node-periodic-low-r1-20261115)
  - [`run_records/node-spike-safety8u-r1-20261115`](file:///home/janvee/k8sight-locust/run_records/node-spike-safety8u-r1-20261115)
  - [`run_records/node-random-spike-safety8u-r1-20261115`](file:///home/janvee/k8sight-locust/run_records/node-random-spike-safety8u-r1-20261115)
- **Validated Dataset Schema Directories:**
  - [`dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01)
  - [`dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01)
  - [`dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01)
  - [`dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01)
  - [`dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01)

#### 3. Empirical Run Breakdown
Every run adheres strictly to the uniform collection protocol:
- **Total Duration:** 420 seconds (7 minutes).
- **Cadence:** Uniform 15-second sampling interval ($N = 29$ samples per run).
- **Phase Breakdown:** Pre-start baseline (120s, ~8–9 samples) $\rightarrow$ Active workload (120s, ~8–9 samples) $\rightarrow$ Cooldown (180s, 12 samples).
- **Target Endpoint:** `http://127.0.0.1:18080/cpu-work?duration=0.05` (50ms compute pulse per request).
- **Data Quality:** `source_integrity: verified`, 0 duplicate timestamps, 0 counter resets, 0 gaps.

| Run Identifier | Pattern | Samples (Obs/Exp) | Active Window | CPU Min / Mean / Max | RAM Min / Mean / Max | CFS Throttling $\Delta$ |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-stable-low-r1-2026111401` | `stable` | 29 / 29 | 8 samples (123s) | 0.29m / 12.56m / 47.30m | 29.04 / 31.18 / 32.71 MiB | 0 |
| `node-increasing-low-r1-20261114` | `increasing` | 29 / 29 | 9 samples (125s) | 0.37m / 13.25m / 63.84m | 22.16 / 25.57 / 27.93 MiB | 0 |
| `node-periodic-low-r1-20261115` | `periodic` | 29 / 29 | 8 samples (125s) | 0.56m / 35.48m / 180.93m | 15.69 / 17.95 / 19.36 MiB | 0 |
| `node-spike-safety8u-r1-20261115` | `spike` | 29 / 29 | 9 samples (123s) | 0.45m / 23.39m / 146.68m | 20.11 / 20.42 / 20.90 MiB | 0 |
| `node-random-spike-safety8u-r1-20261115` | `random_spike` | 29 / 29 | 8 samples (122s) | 0.31m / 19.95m / 96.89m | 21.34 / 21.63 / 22.08 MiB | 0 |

#### 4. What is Already Working
- Full schema validation and provenance tracking (`manifest.json` tracks commit sha, generator sha, timestamps, and pod identities).
- Zero Locust failures or dropped HTTP connections recorded in `locust_failures.csv` across all five runs.
- High-fidelity telemetry capture covering idle baseline, full active phase, and post-workload cooldown.

#### 5. What is Partially Working
- The active load phase is limited to 120 seconds (8–9 points). In contrast, the Stage 1 PHP-Apache benchmark runs featured 300-second or 600-second active phases.
- The two spike runs (`spike-safety8u` and `random-spike-safety8u`) were throttled to low concurrency (4–8 users) as safety verification pulses, preventing full peak saturation against the 200m CPU limit.

#### 6. What is Missing
- Formal acceptance records (`accept-cpu-*.json`) in `dataset_schema_v1/acceptance_records/` exist only for the 37 PHP-Apache runs; no acceptance record was formally minted for the 5 Node.js runs.

#### 7. Sufficiency of Existing Data
**Sufficient for validation and OOD evaluation; insufficient for multi-cycle time-series training.** Existing data provides clean ground truth for testing classifier robustness and 60-second horizon forecasting, but because repeating Locust runs is prohibited, evaluations must operate strictly within these 29-sample traces.

---

### Area 3: Prometheus CPU and Memory Telemetry

#### 1. Existing Implementation
The in-cluster Prometheus deployment monitors container metrics scraped directly from the Kubernetes node cAdvisor endpoint (`/api/v1/nodes/desktop-control-plane/proxy/metrics/cadvisor`):
- Scrape configuration: 15-second `scrape_interval` and `evaluation_interval`.
- Monitored metrics:
  - `container_cpu_usage_seconds_total`
  - `container_memory_working_set_bytes`
  - `container_cpu_cfs_throttled_periods_total`
  - `container_cpu_cfs_periods_total`
  - `container_cpu_cfs_throttled_seconds_total`

#### 2. Evidence and File Paths
- Prometheus Config: [`monitoring/prometheus/prometheus.yml`](file:///home/janvee/k8sight-locust/monitoring/prometheus/prometheus.yml)
- Deployment Manifest: [`monitoring/prometheus/deployment.yaml`](file:///home/janvee/k8sight-locust/monitoring/prometheus/deployment.yaml)
- RBAC Rules: [`monitoring/prometheus/rbac.yaml`](file:///home/janvee/k8sight-locust/monitoring/prometheus/rbac.yaml)
- Ingestion Pipeline: [`ui/backend/live_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/live_pipeline.py#L120-L240)

#### 3. What is Already Working
- cAdvisor correctly labels metrics with `namespace="validation"`, `pod="node-app-*"`, and `container="node-server"`.
- Rate calculation using 1-minute window: `rate(container_cpu_usage_seconds_total{namespace="validation", container="node-server"}[1m])`.
- Memory working set bytes are captured accurately without page-cache distortion.
- Raw CFS throttle counters were scraped and logged in all raw collector payloads.

#### 4. What is Partially Working
- In `observations.csv`, the derived metric `throttled_period_ratio_1m` is null for all Node.js rows with the reason: `"complete aligned counters spanning exactly 60 seconds are unavailable"`. However, the raw cumulative counter `cfs_throttled_periods_total` was successfully tracked (delta was 0 across all runs, confirming zero CPU throttling occurred under 200m limit).
- `container_id` and `pod_uid` fields in `observations.csv` are empty because container ID discovery was skipped during lightweight collector extraction.

#### 5. What is Missing
- Memory throttling or OOM event counters are not tracked (cAdvisor `container_oom_events_total` was not scraped).

#### 6. Sufficiency of Existing Telemetry
**Sufficient.** The captured CPU millicores and memory working set curves are clean, aligned, and fully sufficient for model evaluation.

---

### Area 4: Workload Classification and Out-of-Distribution (OOD) Evaluation

#### 1. Existing Implementation
An exploratory zero-shot evaluation of the production PHP-trained classifier was performed on Node.js data:
- **Trained Model:** `classifier_output_v2/workload_classifier.joblib` (`RandomForest_n400_d7_leaf1_all_16`).
- **Training Baseline:** 255 windows across 27 Stage 1 PHP-Apache runs (500m CPU limit, multi-process Apache).
- **Target Workload:** `validation/node-app` (200m CPU limit, single-threaded Node.js event loop).
- **Sliding Window:** 8 samples (120s duration) with stride 1.

#### 2. Evidence and File Paths
- Evaluation Directory: [`classifier_eval_phase26_node/`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node)
- Full Report: [`classifier_eval_phase26_node/README.md`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/README.md)
- Numerical Metrics: [`classifier_eval_phase26_node/metrics.json`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/metrics.json)
- Confusion Matrix: [`classifier_eval_phase26_node/confusion_matrix.csv`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/confusion_matrix.csv)
- Window Predictions: [`classifier_eval_phase26_node/predictions.csv`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/predictions.csv)

#### 3. Empirical Results
Across the 3 canonical runs evaluated, exactly **4 active sliding windows** existed:

| Window ID | Run ID | True Class | Predicted Class | Confidence | Correct? |
|---|---|:---:|:---:|:---:|:---:|
| `node-stable-low-r1-2026111401_w1` | `node-stable-low-r1` | `stable` | `increasing` | 92.05% | No |
| `node-increasing-low-r1-20261114_w1` | `node-increasing-low-r1` | `increasing` | `spike` | 50.11% | No |
| `node-increasing-low-r1-20261114_w2` | `node-increasing-low-r1` | `increasing` | `increasing` | 51.28% | **Yes** |
| `node-periodic-low-r1-20261115_w1` | `node-periodic-low-r1` | `periodic` | `increasing` | 58.72% | No |

- **Accuracy:** 25.0% (1/4 correct).
- **Balanced Accuracy:** 33.33% across the 3 evaluated classes.

#### 4. Root Cause Analysis (Domain Shift)
1. **Concurrency Architecture (Event Loop vs. Prefork):**
   PHP-Apache smoothed concurrent bursts across worker processes, maintaining low coefficient of variation (`cpu_cv` mean 0.130). Node.js queues synchronous CPU requests on a single thread, creating high step-to-step variance (`cpu_cv` jumped to 0.317–0.711, far above the PHP training maximum of 0.384).
2. **Metric Normalization Inflation at Low Baselines:**
   Features normalized by $\max(\mu, 1.0)$ inflated relative slopes and ranges because Node.js operates at 15–50m versus PHP’s 160m baseline.
3. **Short Trace Duration Dominance (120s vs. 300s):**
   In a 120s run, the transition from idle (0.5m) to active traffic spans half of window 1. Consequently, `stable` exhibited an initial upward slope (`cpu_rel_slope = 0.605`), misclassifying it as `increasing` with 92% confidence. Similarly, 8 samples in `periodic` captured only half an oscillation wave, appearing as a monotonic upward ramp.

#### 5. What is Already Working
- Automated feature extraction pipeline cleanly extracts all 16 statistical features from Node.js observation series.
- Non-destructive, zero-shot evaluation harness accurately logs window predictions, confusions, and class reports without modifying the model.

#### 6. What is Partially Working
- The evaluation was restricted to 3 runs (4 windows).
- The 2 safety runs (`spike` and `random_spike`) were quarantined and excluded from evaluation due to their preliminary user levels (8 users).

#### 7. What is Missing
- The quarantined runs (`spike` and `random_spike`) were never evaluated through the feature extraction and classification pipeline.
- No OOD confidence threshold or uncertainty score is implemented to abstain from prediction when input features fall outside the training distribution.

#### 8. Sufficiency of Existing Data
**Sufficient for diagnostic OOD analysis.** While 4 windows cannot provide statistically definitive accuracy, they provide conclusive empirical proof of domain shift between preforked and event-driven container runtimes.

---

### Area 5: CPU Forecasting Compatibility

#### 1. Existing Implementation
The K8sight forecasting system utilizes pattern-specific univariate time-series forecasters to project CPU load 4 steps (60 seconds) ahead:
- **Candidate Models:** `NaiveModel`, `DriftModel`, `SeasonalNaiveModel` (period=8), `ARIMA`, and `ExponentialSmoothing` (defined in `forecasting_models.py`).
- **Production Forecaster:** `forecast_output_v2/forecasters.joblib` (trained on 27 PHP-Apache runs, tested on 10 held-out PHP runs).
- **Pattern Mappings:**
  - `stable` $\rightarrow$ `naive`
  - `increasing` $\rightarrow$ `drift`
  - `periodic` $\rightarrow$ `seasonal_naive`
  - `spike` $\rightarrow$ `naive`
  - `random_spike` $\rightarrow$ `naive`

#### 2. Evidence and File Paths
- Model Definitions: [`forecasting_models.py`](file:///home/janvee/k8sight-locust/forecasting_models.py)
- Training & Walk-Forward Script: [`forecast_workload.py`](file:///home/janvee/k8sight-locust/forecast_workload.py)
- Production Artifact: [`forecast_output_v2/forecasters.joblib`](file:///home/janvee/k8sight-locust/forecast_output_v2/forecasters.joblib)
- Production Metrics: [`forecast_output_v2/metrics.json`](file:///home/janvee/k8sight-locust/forecast_output_v2/metrics.json)

#### 3. What is Already Working
- **Algorithmic Compatibility:** All candidate classes in `forecasting_models.py` operate on pure numeric vectors (`np.ndarray`) and have no runtime dependencies on workload origin.
- **Dynamic Forecasting in Live Pipeline:** The backend function `forecast_60s()` inside `live_pipeline.py` successfully ingests arbitrary pod CPU timeseries, loads `forecasters.joblib`, and outputs a 4-step forward projection.

#### 4. What is Partially Working
- Walk-forward backtesting in `forecast_workload.py` was executed solely against PHP-Apache datasets (`forecast_output_v2`). It was **never run against the Node.js validation runs**.

#### 5. What is Missing (Critical Architectural Blocker in `forecast_workload.py`)
- In `forecast_workload.py` (lines 61, 481), the walk-forward evaluation enforces:
  $$\text{MIN\_TRAIN} = 12, \quad \text{HORIZON} = 4 \implies \text{Minimum Required Active Points} = 16$$
- Any trace where `len(active_rows) < 16` is automatically skipped by `forecast_workload.py`.
- Because all five Node.js runs feature an active phase of exactly 120 seconds (8 to 9 samples), **none of the Node.js runs can produce walk-forward backtest predictions under the existing `forecast_workload.py` script without adapting `MIN_TRAIN` or expanding the observation window.**
- Memory forecasting is intentionally not implemented across the entire repository (memory right-sizing relies strictly on historical percentiles).

#### 6. Sufficiency of Existing Data
**Sufficient with parameter adaptation.** Over the full 420-second trace (29 points including baseline and cooldown), data is sufficient to test forecaster math. However, for strictly isolated active-phase backtesting, `MIN_TRAIN` must be configured to $\le 5$ points.

---

### Area 6: Right-Sizing Engine Compatibility

#### 1. Existing Implementation
The K8sight right-sizing engine generates Kubernetes container CPU and memory requests and limits by synthesizing:
1. Current deployed configuration baseline (PodTemplateSpec).
2. Predicted workload pattern from the ML classifier.
3. 60-second forward CPU forecast from the forecaster.
4. Historical P50, P95, and maximum percentiles.
5. Explicit safety rules: CPU request = $\max(\text{P50}, \text{Forecast Mean}) \times 1.15$; CPU limit = $\max(\text{P95}, \text{Forecast Max}) \times 1.20$; Memory request = $\text{P95} \times 1.10$; Memory limit = $\text{Max} \times 1.15$.

#### 2. Evidence and File Paths
- Engine Implementation: [`right_sizing_engine.py`](file:///home/janvee/k8sight-locust/right_sizing_engine.py)
- Multi-Baseline Comparison: [`compare_right_sizing_baselines.py`](file:///home/janvee/k8sight-locust/compare_right_sizing_baselines.py)
- V2 Engine Outputs: [`right_sizing_output_v2/`](file:///home/janvee/k8sight-locust/right_sizing_output_v2)
- Multi-Baseline V4 Outputs: [`baseline_comparison_output_v4/`](file:///home/janvee/k8sight-locust/baseline_comparison_output_v4)

#### 3. What is Already Working
- **Dynamic In-Cluster Execution:** In `live_pipeline.py` (lines 780–825), `recommend_resources()` dynamically extracts the active manifest baseline of the discovered container (`cpu_request_mc: 100`, `cpu_limit_mc: 200`, `mem_request_mib: 64`, `mem_limit_mib: 128`), and executes right-sizing safely without divide-by-zero errors.
- **Percentile Engine:** Percentile calculation handles low-magnitude Node.js values (15–60m) cleanly.

#### 4. What is Partially Working
- When the classifier misclassifies a Node.js pattern (e.g. `stable` classified as `increasing`), `recommend_resources()` invokes the `drift` forecaster instead of `naive`, potentially introducing an upward forecast bias into the CPU request recommendation.

#### 5. What is Missing
- **Offline Evaluation on Node.js:** Offline evaluation scripts (`right_sizing_engine.py` and `compare_right_sizing_baselines.py`) have **never been executed on the Node.js validation dataset**.
- **Hardcoded PHP-Apache Baselines in CLI Tools:** When executed via CLI, `right_sizing_engine.py` hardcodes the baseline to PHP-Apache defaults:
  `STATIC_CPU_REQUEST_MC = 200.0`, `STATIC_CPU_LIMIT_MC = 500.0`, `STATIC_MEM_REQUEST_MIB = 64.0`, `STATIC_MEM_LIMIT_MIB = 128.0`.
- **Missing Baseline Competitor Reports:**
  - Zero Robusta KRR reports for `validation/node-app` exist in `reports/krr/`.
  - Zero Kubernetes VPA snapshots for `validation/node-app` exist in `reports/vpa/`.
  - Consequently, comparative baseline evaluation (K8sight vs. KRR vs. VPA) cannot execute offline for Node.js.

#### 6. Sufficiency of Existing Data
**Sufficient for K8sight recommendations; insufficient for third-party baseline comparison.** Node.js telemetry is sufficient to generate K8sight recommendations, but comparing against KRR or VPA is blocked by the absence of historical scan reports for `node-app`.

---

### Area 7: Backend API Integration

#### 1. Existing Implementation
The FastAPI backend (`ui/backend/main.py`) provides REST endpoints for cluster discovery, live metrics streaming, ML intelligence, and baseline comparison.

#### 2. Evidence and File Paths
- Backend Application: [`ui/backend/main.py`](file:///home/janvee/k8sight-locust/ui/backend/main.py)
- Configuration: [`ui/backend/config.py`](file:///home/janvee/k8sight-locust/ui/backend/config.py)
- Live Telemetry & ML Execution: [`ui/backend/live_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/live_pipeline.py)
- Multi-Baseline Comparison: [`ui/backend/comparison_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/comparison_pipeline.py)
- Backend Test Suite: [`test_phase25_backend.py`](file:///home/janvee/k8sight-locust/test_phase25_backend.py)

#### 3. Endpoint Audit & Node.js Support
| Endpoint | Node.js Parameterized Support | Existing Behavior for `validation/node-app` |
|---|:---:|---|
| `GET /api/cluster/namespaces` | **Full** | Dynamically discovers and lists the `validation` namespace. |
| `GET /api/cluster/discovery` | **Full** | Discovers `node-app` deployment, container `node-server`, and flags it as `is_application_candidate: true`. |
| `GET /api/workloads/{ns}/{dep}/metrics` | **Full** | Dynamically queries Prometheus for `namespace="validation"`, `container="node-server"`. |
| `GET /api/workloads/{ns}/{dep}/intelligence` | **Full** | Executes live per-pod classification, 60s forecasting, and right-sizing against `node-app` 100m/200m baseline. Attaches unvalidated workload advisory disclosure. |
| `GET /api/workloads/{ns}/{dep}/comparison` | **Full** | Resolves `node-app` manifest baseline; gracefully reports KRR and VPA as unavailable with explicit reasons. |
| `GET /api/workloads` | **None** | Hardcoded to PHP-Apache synthetic load pattern descriptors (`config.WORKLOAD_PATTERNS`). |
| `GET /api/ml/classification` | **None** | Hardcoded to read PHP-Apache `classifier_output_v2/metrics.json`. |
| `GET /api/ml/forecasting` | **None** | Hardcoded to read PHP-Apache `forecast_output_v1/metrics.json`. |
| `GET /api/rightsizing` | **None** | Hardcoded to read PHP-Apache `right_sizing_output_v1/recommendations.json`. |

#### 4. What is Already Working
- Full dynamic cluster discovery and automatic resolution of single-container workloads (`node-server`).
- Safeguard enforcement: multi-container workloads require container selection; active pods require $\ge 8$ samples or recommendations are safely withheld.
- Workload-aware advisory disclosure attached to responses when querying non-reference workloads:
  `validation_status: "unvalidated_workload_type"`
  `advisory_notice.message: "Cross-Workload ML Advisory: The active Random Forest V2 model was trained on HTTP microbenchmark patterns (php-apache)..."`

#### 5. What is Partially Working
- Live intelligence endpoints work when the cluster is live and pods are generating telemetry, but there is no endpoint to replay or inspect the 5 archived Node.js validation runs.

#### 6. What is Missing
- The static analytics endpoints (`/api/ml/classification`, `/api/ml/forecasting`, `/api/rightsizing`) do not accept workload parameters and cannot serve the Node.js OOD evaluation results stored in `classifier_eval_phase26_node/`.

#### 7. Sufficiency of Existing Implementation
**Sufficient for live operations; missing offline validation endpoints.** The backend architecture is fully capable of processing live Node.js workloads, but lacks endpoints to expose completed Phase 2.6 offline evaluation artifacts.

---

### Area 8: Existing Frontend Workload-Selection Support (Inspection Only)

#### 1. Existing Implementation
The React single-page application (`ui/frontend/`) features an enterprise dashboard interface with global state management for workload selection.

#### 2. Evidence and File Paths
- Global Workload State: [`ui/frontend/src/context/WorkloadContext.jsx`](file:///home/janvee/k8sight-locust/ui/frontend/src/context/WorkloadContext.jsx)
- Top Navigation & Sidebar: [`ui/frontend/src/layouts/MainLayout.jsx`](file:///home/janvee/k8sight-locust/ui/frontend/src/layouts/MainLayout.jsx)
- Discovery & Selection Page: [`ui/frontend/src/pages/WorkloadsPage.jsx`](file:///home/janvee/k8sight-locust/ui/frontend/src/pages/WorkloadsPage.jsx)
- Workload Intelligence Page: [`ui/frontend/src/pages/WorkloadIntelligencePage.jsx`](file:///home/janvee/k8sight-locust/ui/frontend/src/pages/WorkloadIntelligencePage.jsx)
- Multi-Baseline Comparison Page: [`ui/frontend/src/pages/ComparisonPage.jsx`](file:///home/janvee/k8sight-locust/ui/frontend/src/pages/ComparisonPage.jsx)
- Frontend Test Suite: [`test_phase25_step3_frontend.py`](file:///home/janvee/k8sight-locust/test_phase25_step3_frontend.py)

#### 3. What is Already Working
- **Workload Selection Architecture (`WorkloadContext.jsx`):**
  - Maintains `selectedNamespace`, `selectedDeploymentName`, and `selectedContainer` across all views.
  - Automatically loads cluster discovery from `/api/cluster/discovery` on initialization.
  - Persists selections to `localStorage` (`k8sight-selected-workload`).
  - Automatically resets telemetry and clears old data immediately upon workload switching to prevent displaying stale metrics.
  - Auto-selects the sole container for single-container deployments (`node-server`).
- **Global Header Badge (`MainLayout.jsx`):**
  - Shows current active target: `Target: node-app / node-server`.
  - Displays dynamic badge: `Reference Workload` (for `default/php-apache`) versus `Inspected Candidate` (for `validation/node-app`).
- **Discovery Page (`WorkloadsPage.jsx`):**
  - Discovers the `validation` namespace button.
  - Clicking `validation` renders the `node-app` deployment card and pod list.
  - Clicking `node-app` sets it as the active global workload.
- **Dynamic Pages:**
  - `WorkloadIntelligencePage.jsx` queries `/api/workloads/{ns}/{dep}/intelligence` and displays the live telemetry stream, predicted pattern, 60s CPU forecast, and right-sizing recommendation for `node-app`.
  - `ComparisonPage.jsx` queries `/api/workloads/{ns}/{dep}/comparison` and displays `node-app` manifest baseline cards alongside K8sight recommendations while gracefully presenting empty-state alerts for missing VPA/KRR baselines.

#### 4. What is Partially Working
- In `WorkloadIntelligencePage.jsx`, the bottom "Benchmark Pattern Explorer" tab is hardcoded to benchmark pattern artifacts (`api.mlClassification()`, `api.mlForecasting()`, `api.monitoringSeries()`), which only fetch PHP-Apache artifacts.

#### 5. What is Missing
- There is no UI view or tab dedicated to inspecting the completed Phase 2.6 Node.js OOD evaluation results (`classifier_eval_phase26_node/`), confusion matrix, or accuracy comparison.
- The `/ml-analysis` page (`MlAnalysis.jsx`) does not consume `WorkloadContext` and exclusively displays Stage 1 PHP-Apache classifier metrics.

#### 6. Sufficiency of Existing Implementation
**Sufficient for live workload switching and monitoring; missing offline validation views.** The frontend cleanly supports selecting and inspecting `validation/node-app` in live cluster mode, but provides no facility to view offline Phase 2.6 validation artifacts.

---

## Final Capability Matrix

| Capability | Status | Evidence | Remaining Work |
|---|---|---|---|
| **Kubernetes deployment** | **Completed and validated** | [`workloads/node-app/node-app.yaml`](file:///home/janvee/k8sight-locust/workloads/node-app/node-app.yaml), [`server.js`](file:///home/janvee/k8sight-locust/workloads/node-app/server.js) | None for validation. Optional: publish hermetic Docker image and add VPA/HPA CRD manifests. |
| **Monitoring** | **Completed and validated** | [`monitoring/prometheus/prometheus.yml`](file:///home/janvee/k8sight-locust/monitoring/prometheus/prometheus.yml), 5 run observation files in [`dataset_schema_v1/validated_runs_phase26/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/) | None. Continuous 15s cAdvisor telemetry is fully operational and validated across all 5 patterns. |
| **Classification** | **Completed with limitations** | [`classifier_eval_phase26_node/`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node) (4 windows, 25% accuracy) | Evaluate the 2 quarantined safety runs (`spike` and `random_spike`). Implement OOD confidence thresholding to flag domain shift. |
| **Forecasting** | **Experimental** | [`forecasting_models.py`](file:///home/janvee/k8sight-locust/forecasting_models.py), [`forecast_output_v2/forecasters.joblib`](file:///home/janvee/k8sight-locust/forecast_output_v2/forecasters.joblib) | Execute offline walk-forward forecasting evaluation on Node.js runs with adapted `MIN_TRAIN` ($\le 5$) to accommodate 120s active traces. |
| **Right-sizing** | **Experimental** | [`ui/backend/live_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/live_pipeline.py#L775-L825), [`right_sizing_engine.py`](file:///home/janvee/k8sight-locust/right_sizing_engine.py) | Run offline right-sizing evaluation on Node.js runs with container-specific baselines (100m/200m). Obtain Robusta KRR / VPA scans for baseline comparison. |
| **Backend integration** | **Completed with limitations** | [`ui/backend/main.py`](file:///home/janvee/k8sight-locust/ui/backend/main.py#L1336-L1416), [`test_phase25_backend.py`](file:///home/janvee/k8sight-locust/test_phase25_backend.py) | Expose endpoints for Phase 2.6 offline evaluation results (`classifier_eval_phase26_node`) and Node.js forecasting / right-sizing artifacts. |

---

## Methodological & Safety Compliance Verification

- **PHP-Apache as Exclusive Training Source:** Preserved. No Node.js data was introduced into `combined_all_patterns_ml.csv` or `training_datasets/`.
- **Node.js Data as Independent Validation:** Preserved. Node.js data remains isolated in `dataset_schema_v1/validated_runs_phase26/` and `classifier_eval_phase26_node/`.
- **No Model Retraining or Modification:** Preserved. `classifier_output_v2` and `forecast_output_v2` remain frozen.
- **No Repeated Locust Experiments:** Preserved. No traffic was generated; audit relied exclusively on existing run records.
- **Strict Read-Only Audit:** Preserved. No source code, Kubernetes resources, Docker daemons, or UI components were altered.
