# K8sight: AI-Powered Kubernetes Resource Optimization

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688.svg)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18.2+-61DAFB.svg)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-5.1+-646CFF.svg)](https://vitejs.dev/)
[![Status](https://img.shields.io/badge/Status-Research%20Prototype%20(Advisory%20Only)-orange.svg)](#limitations-and-future-work)

> **K8sight** is an experimental, pattern-aware Kubernetes resource optimization framework. It integrates real-time Prometheus monitoring, workload pattern classification, short-horizon CPU demand forecasting, Linux CFS throttling-aware safety floors, and right-sizing recommendations into an interactive operator dashboard.

> [!IMPORTANT]
> **Strictly Advisory Research Prototype**: K8sight operates in an advisory-only mode. It produces resource sizing recommendations for review and evaluation, but does **not** mutate live Kubernetes cluster specifications, execute mutating webhooks, or alter running pod resources.

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Key Capabilities](#key-capabilities)
- [System Architecture](#system-architecture)
- [Repository Structure](#repository-structure)
- [Research and Evaluation](#research-and-evaluation)
  - [Dataset Lineage and Composition (V2 Dataset)](#dataset-lineage-and-composition-v2-dataset)
  - [Workload Classification & Probability Calibration](#workload-classification--probability-calibration)
  - [Memory Feature Ablation & CFS Censoring Signal](#memory-feature-ablation--cfs-censoring-signal)
  - [CPU Demand Forecasting & End-to-End Evaluation](#cpu-demand-forecasting--end-to-end-evaluation)
  - [Linux CFS Quota Throttling & Lower-Bound Estimation](#linux-cfs-quota-throttling--lower-bound-estimation)
  - [Memory Headroom Floor & Fail-Closed Reduction Gates](#memory-headroom-floor--fail-closed-reduction-gates)
  - [Multi-Baseline Sizing Comparison (V5 Matrix)](#multi-baseline-sizing-comparison-v5-matrix)
  - [Cross-Stack Node.js Workload Status](#cross-stack-nodejs-workload-status)
- [Technology Stack](#technology-stack)
- [Setup and Execution](#setup-and-execution)
  - [Quickstart with Makefile](#quickstart-with-makefile)
  - [Manual Execution](#manual-execution)
- [Limitations and Future Work](#limitations-and-future-work)

---

## Problem Statement

Configuring resource requests and limits in Kubernetes is traditionally static, error-prone, and inefficient:

1. **Over-provisioning**: Cloud engineers routinely allocate excess CPU and memory buffers to prevent outages, leading to severe resource wastage and inflated cloud costs.
2. **Under-provisioning & CFS Censoring**: Setting CPU limits too low induces severe Completely Fair Scheduler (CFS) quota throttling. Crucially, when containers are throttled at their CFS quota ceiling, observed CPU usage metrics flatten at the quota limit, creating a **statistically right-censored observation** that conceals the true latent CPU demand.
3. **Memory Sizing & OOM Vulnerability**: Aggressively reducing memory limits based on short-term percentiles risks catastrophic `OOMKilled` pod terminations. Safe memory sizing requires deterministic headroom floors and fail-closed termination gates.
4. **Shortcomings of Existing Tools**:
   - **Horizontal Pod Autoscaler (HPA)** scales replica counts reactively based on metric thresholds, but cannot right-size vertical pod configurations.
   - **Vertical Pod Autoscaler (VPA)** adjusts resource requests using long-term historical percentiles; during prolonged idle intervals, VPA recommendations decay toward minimum idle baselines (e.g. 25m CPU target under 14-day quiescent conditions), leaving workloads vulnerable to sudden demand spikes.
   - **Robusta KRR (Kubernetes Resource Recommendations)** calculates recommendations from historical Prometheus percentiles ($P_{95}$ CPU, peak memory buffer); however, standard tool configurations apply minimum allocation floors (`--memory_min_value=100Mi`), which over-allocate memory for lightweight microservices regardless of observed traffic patterns.

**K8sight** addresses these challenges by combining pattern recognition with short-horizon predictive modeling and CFS-aware safety policies. By recognizing whether an application is experiencing steady, ramping, oscillating, or bursty traffic, K8sight produces pattern-informed, forecast-driven resource recommendations.

---

## Key Capabilities

- **Kubernetes Workload Telemetry via Prometheus**: Ingests container-level CPU usage (`rate(container_cpu_usage_seconds_total[1m])`), memory working set (`container_memory_working_set_bytes`), and Linux CFS throttling counters (`container_cpu_cfs_throttled_periods_total`) at 15-second intervals.
- **Workload Pattern Classification (Random Forest V2)**: Identifies five distinct behavioral traffic regimes (`stable`, `increasing`, `periodic`, `spike`, and `random_spike`) using a 16-feature Random Forest model trained on 27 runs and evaluated on 10 held-out test runs.
- **Calibrated Class Probabilities & Abstention**: Uses `CalibratedClassifierCV` (sigmoid method) grouped by run to generate well-calibrated confidence estimates. When maximum class probability falls below threshold (0.60), the system abstains from classification and falls back to safe default policies.
- **60-Second-Ahead CPU Demand Forecasting**: Generates multi-step predictive forecasts across four 15-second horizons (15s, 30s, 45s, and 60s) using pattern-specialized time-series models (Holt-Winters, Seasonal Naive, Drift, and Moving Average).
- **CFS Throttling Detection & Lower-Bound Estimation**: Replaces unvalidated offline threshold proxies with Linux CFS counter ratios (`delta_throttled / delta_total`). Quantifies observed throttling and explicitly tags CPU sizing proposals under heavy throttling as lower bounds (`cpu_estimate_type="LOWER_BOUND"`).
- **Deterministic Memory Safety Floors**: Enforces a strict headroom floor ($1.5\times$ observed maximum memory and $\ge$ cross-pattern peak window-mean floor of 40 MiB for `php-apache`). Rejects unsafe 25 MiB limits.
- **Fail-Closed Reduction Gates**: Inspects container termination telemetry (`last_terminated_reason` and restart counts). Unclean terminations (`OOMKilled`, `Error`) or restarts $> 0$ strictly block memory reduction.
- **Multi-Baseline Recommendation Comparison**: Transparently benchmarks K8sight recommendations against deployed Static allocations, Robusta KRR configured offline recommendations, and Kubernetes VPA historical decay baselines with trace-only outcome replays.
- **Strictly Advisory Model**: Recommendations are non-intrusive and advisory; human cluster operators review suggestions in the UI and apply configuration changes manually.

---

## System Architecture

K8sight operates across three interconnected layers:
1. **Locust Experiment & Telemetry Layer**: Generates synthetic load patterns against the target microservice, while Prometheus scrapes metrics at a 15-second cadence.
2. **Machine Learning & Right-Sizing Engine**: Ingests metric windows, classifies traffic patterns, forecasts next-60-second CPU demand, detects CFS censoring, and evaluates right-sizing rules—combining CPU forecasts with historical percentiles for CPU, and using empirical memory percentiles with deterministic safety floors for memory.
3. **Application & Gateway Layer**: A FastAPI backend exposes telemetry and evaluation artifacts via REST API endpoints, consumed by an interactive React/Vite dashboard.

```mermaid
flowchart TD
    subgraph Cluster["Kubernetes Workload & Observability"]
        Target["php-apache (hpa-example)<br/>Namespace: default"]
        Locust["Locust Load Generator<br/>(5 Pattern Shapes)"]
        Prom["Prometheus Server<br/>(15s Scrape Cadence)"]
        Locust -->|HTTP Load| Target
        Prom -->|Scrape cAdvisor| Target
    end

    subgraph MLLayer["Offline & Live ML Pipelines"]
        Telemetry["Telemetry Ingestion<br/>(15s Aligned Windows)"]
        Classifier["Pattern Classifier<br/>(Random Forest V2 + Calibration)"]
        Forecaster["CPU Forecaster<br/>(Holt-Winters / Seasonal Naive / Drift)"]
        CFSEngine["CFS Censoring Detector<br/>(delta_throttled / delta_total)"]
        RSEngine["Right-Sizing Safety Engine<br/>(CFS Lower-Bound Tagging<br/>1.5x Memory Floor & OOM Gate)"]
        Baselines["Baseline Comparator (V5)<br/>(Static vs KRR vs VPA)"]

        Prom -->|Live Queries| Telemetry
        Telemetry --> Classifier
        Telemetry --> CFSEngine
        Classifier -->|Detected Pattern| Forecaster
        Forecaster -->|60s CPU Forecast| RSEngine
        CFSEngine -->|Censoring Flags| RSEngine
        Telemetry -->|Historical Telemetry| RSEngine
        RSEngine --> Baselines
    end

    subgraph AppLayer["User Interface & API Gateway (ui/)"]
        Backend["FastAPI Backend Gateway<br/>(Port 8000)"]
        Frontend["React / Vite Frontend<br/>(Port 5173)"]
        Operator["Cluster Operator<br/>(Manual Review & Application)"]

        RSEngine -->|Recommendations| Backend
        Baselines -->|Comparison Matrix| Backend
        Telemetry -->|Series Data| Backend
        Backend -->|REST API JSON| Frontend
        Frontend -->|Visual Analysis| Operator
        Operator -.->|Manual kubectl apply| Target
    end
```

---

## Repository Structure

```
k8sight-locust/
├── README.md                              # Top-level project documentation
├── requirements.txt                       # Pinned project dependencies
├── Makefile                               # Automated lifecycle targets (test, lint, run)
├── pytest.ini                             # Pytest configuration with integration filters
├── .gitignore                             # Monorepo ignore rules with whitelisted evaluation artifacts
│
├── ui/                                    # Frontend dashboard and backend API gateway
│   ├── README.md                          # Detailed UI component documentation
│   ├── backend/                           # FastAPI gateway application
│   │   ├── main.py                        # REST API routes (/api/overview, /api/live, /api/rightsizing, etc.)
│   │   ├── config.py                      # Dynamic data directory configuration (K8SIGHT_DATA_DIR)
│   │   ├── live_pipeline.py               # Live Prometheus querying, ML inference, and sizing pipeline
│   │   └── requirements.txt               # Backend-specific dependencies
│   └── frontend/                          # React 18 / Vite single-page application
│       ├── package.json                   # Frontend dependencies (React, Vite, React Router)
│       └── src/                           # UI views (Overview, Monitoring, ML Analysis, Right-Sizing, etc.)
│
├── dataset_schema_v1/                     # Experimental datasets and run acceptance framework
│   ├── acceptance_records/                # 37 validated run acceptance records (JSON)
│   ├── training_datasets/
│   │   ├── k8sight_cpu_memory_v1/         # V1 dataset (15 runs: 10 train, 5 test)
│   │   └── k8sight_cpu_memory_v2/         # V2 dataset (37 runs: 27 train, 10 test)
│   └── tests/                             # Dataset integrity and policy tests
│
├── classifier_output_v2/                  # Random Forest V2 classification artifacts
├── classifier_output_v2_repro/            # Calibrated classifier and abstention evaluation artifacts
├── classifier_ablation_output_v1/         # Memory feature ablation evaluation report
├── forecast_output_v2/                    # CPU forecaster evaluation artifacts
├── forecast_output_v3/                    # End-to-end forecasting evaluation (routed vs oracle)
├── cfs_censoring_analysis_v1/             # Empirical CFS quota throttling analysis (60 runs)
├── right_sizing_output_v3/                # Right-sizing engine outputs with memory floors
├── baseline_comparison_output_v5/         # Multi-baseline comparison matrix with honest labels
│
├── tools/                                 # Research and diagnostic scripts
│   ├── check_data_availability.py         # Lineage checker validating all 37 runs on disk
│   ├── analyze_cfs_censoring.py           # CFS throttling and censoring analysis tool
│   ├── calibrate_classifier.py            # CalibratedClassifierCV & abstention evaluation
│   ├── memory_feature_ablation.py         # Feature importance and ablation study
│   ├── evaluate_e2e_forecasting.py        # End-to-end forecasting error routing evaluation
│   └── uncensored_collection_plan.md      # Protocol for collecting 2000m uncensored traces
│
├── docs/                                  # Project documentation and audit logs
│   ├── DATA_LINEAGE.md                    # Complete 37-run provenance and file integrity log
│   ├── NEEDS_LIVE_CLUSTER.md              # Requirements requiring a live Kubernetes cluster
│   └── FIX_LOG.md                         # Audit findings and resolution log
│
├── right_sizing_engine.py                 # Pattern-aware right-sizing decision engine
├── compare_right_sizing_baselines.py      # Multi-baseline comparison harness (Static, KRR, VPA)
├── forecast_workload.py                   # Walk-forward forecaster training and evaluation script
└── forecasting_models.py                  # Time-series model implementations (Holt-Winters, etc.)
```

---

## Research and Evaluation

### Dataset Lineage and Composition (V2 Dataset)

All production models and validation evaluations in K8sight utilize the **V2 Dataset** (`k8sight_cpu_memory_v2`), expanding upon the legacy 15-run V1 benchmark:
- **Total Benchmark Runs**: 37 accepted PHP-Apache benchmark runs.
- **Partitioning**: Stratified run-level split with zero overlap across runs.
  - **Training Partition**: 27 runs (255 active feature windows).
  - **Held-Out Test Partition**: 10 runs (93 active feature windows).
- **Physical Lineage**: 148 out of 148 expected files verified on disk across 37 runs (`tools/check_data_availability.py`). Complete lineage is documented in [`docs/DATA_LINEAGE.md`](docs/DATA_LINEAGE.md).

### Workload Classification & Probability Calibration

Workload classification maps 8-sample (120-second) telemetry windows into one of five traffic patterns using a 16-feature **Random Forest Classifier V2** (400 estimators, max depth 7):
- **Window-Level Test Accuracy**: **73.1%** (68 of 93 held-out test windows correct).
- **Run-Level Test Accuracy (Majority Vote)**: **70.0%** (7 of 10 test runs correctly classified).
- **Bootstrap 95% Confidence Interval (1,000 iterations)**: **[40.0%, 100.0%]**.
- **Probability Calibration (`CalibratedClassifierCV`)**:
  - Calibrated Window Accuracy: **75.3%**; Calibrated Run Accuracy: **70.0%**.
  - **Abstention Policy**: When maximum predicted probability falls below 0.60, the classifier abstains and holds the resource recommendation at safe baseline (`action="Keep"`).
  - At confidence threshold 0.60: abstention rate is **39.8%**, and classification accuracy on accepted windows increases to **82.1%**.

### Memory Feature Ablation & CFS Censoring Signal

An ablation study (`tools/memory_feature_ablation.py`) revealed the underlying mechanism of classification under CFS throttling:
- **Feature Importance**: Memory features (`mem_rel_range`, `mem_rel_slope`, `mem_cpu_corr`) account for **50.5%** of total Random Forest feature importance.
- **Ablation Impact**: Completely dropping memory features causes window classification accuracy to collapse from **73.1% to 38.7%** (-34.4%) and run accuracy to collapse from **80.0% to 40.0%** (-40.0%).
- **Causality**: Because the static 500m CPU limit induced heavy CFS throttling (flattening CPU consumption peaks at 500m across 83.2% of periods), CPU metrics alone were severely censored. Memory consumption, which remained below the 128 MiB ceiling, carried the compensatory signal distinguishing load shapes.

### CPU Demand Forecasting & End-to-End Evaluation

Forecasting predicts CPU millicores across four 15-second horizons (15s, 30s, 45s, and 60s) using walk-forward testing:
- **E2E Routing Evaluation (`tools/evaluate_e2e_forecasting.py`)**:
  - **Ground-Truth-Routed MAE**: **64.42 mc** (RMSE: 85.99 mc).
  - **Predicted-Routed MAE**: **65.99 mc** (RMSE: 85.39 mc).
  - **Naive Baseline MAE**: **68.00 mc** (RMSE: 90.01 mc).
  - **Routing Overhead ($\Delta$ MAE)**: **+1.58 mc (+2.4%)**, paired t-test $p = 0.584$ (statistically indistinguishable from oracle routing).
- Even with 3 misclassified test runs, pattern-routed forecasting is modestly better than the naive baseline overall (65.99 vs 68.00 mc MAE). The gain comes mainly from increasing workloads; stable workloads were worse than naive after routing, because misclassified runs were sent to the wrong forecasting model.

### Linux CFS Quota Throttling & Lower-Bound Estimation

Analysis across 60 benchmark runs (55 valid PHP-Apache runs) in `cfs_censoring_analysis_v1/`:
- **Empirical Throttled Ratio**: Mean **83.24%** of 100ms CFS periods experienced throttling under stress load (min 54.95%, max 96.54%, median 84.06%).
- **Censoring Prevalence**: **100% of stress benchmark runs were statistically right-censored** at the 500m CPU limit.
- **Engine Response**: When `cfs_throttled_period_ratio > 0.05` or `frac_samples_near_limit_10pct > 0.10`:
  - `is_potentially_censored = True`
  - `cpu_estimate_type = "LOWER_BOUND"`
  - Resource reductions are strictly blocked (`allow_cpu_reduce = False`), ensuring safety under throttled conditions.

### Memory Headroom Floor & Fail-Closed Reduction Gates

To eliminate memory reduction vulnerabilities:
- **Headroom Floor**: The recommended memory limit is enforced to be at least $1.5\times$ observed maximum memory and $\ge$ the cross-pattern peak window-mean floor (`PHP_APACHE_MAX_WINDOW_MEAN_MIB = 40.0`). The unsafe 25 MiB limit is completely rejected (sized to $\ge 40$ MiB).
- **Observation Window Gate**: Any trace with $< 20$ samples (5 minutes at 15s cadence) has memory reduction blocked.
- **Fail-Closed OOM Gates**: Container restart counts $> 0$ or unclean termination reasons (`OOMKilled`, `Error`) strictly block memory reduction.

### Multi-Baseline Sizing Comparison (V5 Matrix)

Evaluated across the 10 held-out test runs of the V2 dataset (`baseline_comparison_output_v5/`):

| Tool | Workload Pattern | Evaluation Mode | Honest Provenance Label | CPU Req (m) | CPU Lim (m) | Mem Req (Mi) | Mem Lim (Mi) |
|:---|:---|:---|:---|---:|---:|---:|---:|
| **Static Baseline** | deployed_config | deployed_configuration | Reference deployed configuration | 200 | 500 | 64 | 128 |
| **K8sight** | stable | forecast_informed_active | Pattern-specific dynamic headroom | 680 | 890 | 25 | 40 |
| **K8sight** | increasing | forecast_informed_active | Pattern-specific dynamic headroom | 680 | 890 | 25 | 40 |
| **K8sight** | periodic | forecast_informed_active | Pattern-specific dynamic headroom | 580 | 760 | 35 | 45 |
| **K8sight** | spike | forecast_informed_active | Pattern-specific dynamic headroom | 570 | 750 | 45 | 60 |
| **K8sight** | random_spike | forecast_informed_active | Pattern-specific dynamic headroom | 570 | 750 | 40 | 50 |
| **Robusta KRR** | all patterns (mean) | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (100Mi floor) | 491 | Unset | 100 | 100 |
| **Robusta KRR** | all patterns (mean) | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak) | 491 | Unset | 32 | 32 |
| **Kubernetes VPA** | aggregate | historical_idle_decay_floor | Historical idle snapshot, not concurrent | 25 | Unset | 250 | Unset |

#### Trace-Only Outcome Replay Metrics
Post-hoc simulation of historical benchmark observation traces against candidate resource limits:
- **Static Baseline**: 2.98% mean trace throttling risk, 0.0% OOM risk.
- **K8sight**: 0.0% mean trace throttling risk (730m–930m limit contains bursts), 0.0% OOM risk (40Mi–60Mi limit covers working set).
- **Robusta KRR**: 0.0% trace throttling risk (CPU limit unset by design; unconstrained on node), 0.0% OOM risk.
- **Kubernetes VPA**: 0.0% trace throttling risk (limits unset), 0.0% OOM risk.
*(Disclaimer: Trace replay metrics are simulated post-hoc calculations against recorded traces; not live in-cluster measurements under applied control.)*

### Cross-Stack Node.js Workload Status

- **Status**: **Integrated, Advisory, Unvalidated**.
- **Integration**: Deployed in namespace `validation` (`node-app`), discovered via cluster discovery API, and monitored in Grafana and K8sight UI.
- **Classification Performance**: Canonical window accuracy is **1 out of 4 (25.0%)**, with prediction confidence $\le 0.45$, confirming severe out-of-distribution domain shift from PHP to Node.js.
- **Resource Sizing**: Generates advisory recommendations (memory working set 17–40 MiB), but recommendations have never been applied in closed-loop cluster control.

---

## Technology Stack

- **Frontend**: React 18, Vite 5, React Router DOM 6, Vanilla CSS theme tokens.
- **Backend API Gateway**: Python 3.10+, FastAPI, Uvicorn.
- **Machine Learning**: `scikit-learn` (Random Forest, CalibratedClassifierCV), `statsmodels` (Holt-Winters), `pandas`, `numpy`, `joblib`.
- **Benchmarking & Observability**: Locust (custom LoadTestShapes), Kubernetes, Prometheus (15s cAdvisor scraping), Grafana.

---

## Setup and Execution

### Quickstart with Makefile

```bash
# Set up Python virtual environment and install dependencies
make venv

# Run full offline test suite (excluding integration tests)
make test

# Start FastAPI backend gateway (Port 8000)
make run-backend

# Start Vite frontend dev server (Port 5173)
make run-frontend
```

### Manual Execution

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Verify dataset lineage and data availability
python3 tools/check_data_availability.py

# 3. Run test suite
pytest -q

# 4. Run offline ML pipelines
python3 forecast_workload.py --seasonal-period 4
python3 right_sizing_engine.py
python3 compare_right_sizing_baselines.py --right-sizing-dir right_sizing_output_v3 --split-mapping dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/split_mapping.json --output-dir baseline_comparison_output_v5
```

---

## Limitations and Future Work

1. **Advisory Prototype**: K8sight does not mutate live Kubernetes deployments; recommendations require manual operator verification.
2. **Censored Training Traces**: Models were trained on 500m-capped traces experiencing 83.2% CFS throttling. Uncensored 2000m traces require a live Kubernetes cluster (see [`docs/NEEDS_LIVE_CLUSTER.md`](docs/NEEDS_LIVE_CLUSTER.md)).
3. **Cross-Workload Generalization**: Node.js validation confirmed that classifiers trained on PHP-Apache cannot zero-shot transfer to asynchronous single-threaded runtimes (25% accuracy). Runtime-specific models or transfer learning are required.
4. **Short Forecasting Horizon**: Forecasting is bounded to 60 seconds (four 15-second steps).
