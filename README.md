# K8sight: AI-Powered Kubernetes Resource Optimization

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688.svg)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18.2+-61DAFB.svg)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-5.1+-646CFF.svg)](https://vitejs.dev/)
[![Status](https://img.shields.io/badge/Status-Research%20Prototype-orange.svg)](#limitations-and-future-work)

> **K8sight** is an experimental, pattern-aware Kubernetes resource optimization framework. It integrates real-time Prometheus monitoring, workload pattern classification, short-horizon CPU demand forecasting, and right-sizing recommendations into an interactive operator dashboard.

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Key Capabilities](#key-capabilities)
- [System Architecture](#system-architecture)
- [Repository Structure](#repository-structure)
- [Research and Evaluation](#research-and-evaluation)
  - [Workload Classification](#workload-classification)
  - [CPU Demand Forecasting](#cpu-demand-forecasting)
  - [Right-Sizing and Baseline Comparison](#right-sizing-and-baseline-comparison)
- [Technology Stack](#technology-stack)
- [Setup and Execution](#setup-and-execution)
  - [Prerequisites](#prerequisites)
  - [Backend Gateway Setup](#backend-gateway-setup)
  - [Frontend Setup](#frontend-setup)
  - [Offline ML and Comparison Pipelines](#offline-ml-and-comparison-pipelines)
- [Limitations and Future Work](#limitations-and-future-work)

---

## Problem Statement

Configuring resource requests and limits in Kubernetes is traditionally static, error-prone, and inefficient:

1. **Over-provisioning**: Cloud engineers routinely allocate excess CPU and memory buffers to prevent outages, leading to severe resource wastage and inflated cloud costs.
2. **Under-provisioning**: Setting requests or limits too aggressively risks severe CPU throttling via the Completely Fair Scheduler (CFS) or Out-Of-Memory (OOM) pod terminations.
3. **Shortcomings of Existing Tools**:
   - **Horizontal Pod Autoscaler (HPA)** scales replica counts reactively based on current metric thresholds, but cannot right-size vertical pod configurations.
   - **Vertical Pod Autoscaler (VPA)** adjusts resource requests using long-term historical percentiles; during prolonged idle or low-traffic intervals, VPA recommendations decay toward minimum idle baselines, leaving workloads vulnerable to sudden demand spikes.
   - **Robusta KRR (Kubernetes Resource Recommendations)** calculates recommendations from historical Prometheus percentiles (e.g., $P_{95}$ CPU, peak memory buffer); however, standard tool configurations often include minimum allocation floors (such as the `--memory_min_value=100Mi` flag used in our tested benchmark configuration), which can over-allocate memory for lightweight microservices regardless of observed traffic patterns.

**K8sight** addresses this gap by combining pattern recognition with short-horizon predictive modeling. By recognizing whether an application is experiencing steady, ramping, oscillating, or bursty traffic, K8sight produces pattern-informed, forecast-driven resource recommendations.

---

## Key Capabilities

- **Kubernetes Workload Telemetry via Prometheus**: Ingests container-level CPU usage (`rate(container_cpu_usage_seconds_total[1m])`) and memory working set (`container_memory_working_set_bytes`) at 15-second intervals.
- **Workload Pattern Classification**: Identifies five distinct behavioral traffic regimes (`stable`, `increasing`, `periodic`, `spike`, and `random_spike`) using a trained Logistic Regression classifier.
- **60-Second-Ahead CPU Demand Forecasting**: Generates multi-step predictive forecasts across four 15-second horizons (15s, 30s, 45s, and 60s) using pattern-specialized time-series models.
- **Dynamic Resource Right-Sizing**: Computes CPU recommendations using 60-second-ahead CPU demand forecasts combined with historical CPU percentiles ($P_{90}$ and $P_{99}$), and computes memory recommendations using historical memory percentiles and safety headroom buffers. Memory forecasting is explicitly not implemented.
- **Multi-Baseline Recommendation Comparison**: Transparently benchmarks K8sight recommendations against deployed Static allocations, Robusta KRR configured offline recommendations, and Kubernetes VPA historical decay baselines.
- **Strictly Advisory Model**: Recommendations are non-intrusive and advisory; human cluster operators review suggestions in the UI and apply configuration changes manually. K8sight does not execute automated mutating webhooks in production.

---

## System Architecture

K8sight operates across three interconnected layers:
1. **Locust Experiment & Telemetry Layer**: Generates synthetic load patterns against the target microservice, while Prometheus scrapes metrics at a 15-second cadence.
2. **Machine Learning & Right-Sizing Engine**: Ingests metric windows, classifies traffic patterns, forecasts next-60-second CPU demand, and evaluates right-sizing rules—combining CPU forecasts with historical CPU percentiles for CPU, and using empirical memory percentiles with safety headroom for memory—against baseline tools.
3. **Application & Gateway Layer**: A FastAPI backend exposes telemetry and evaluation artifacts via REST API endpoints, consumed by a React/Vite dashboard.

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
        Classifier["Pattern Classifier<br/>(Logistic Regression)"]
        Forecaster["CPU Forecaster<br/>(Drift / Seasonal Naive / Naive)"]
        RSEngine["Right-Sizing Engine<br/>(CPU: Forecast + Percentiles<br/>Mem: Historical Percentiles)"]
        Baselines["Baseline Comparator<br/>(Static vs KRR vs VPA)"]

        Prom -->|Live Queries| Telemetry
        Telemetry --> Classifier
        Classifier -->|Detected Pattern| Forecaster
        Forecaster -->|60s CPU Forecast| RSEngine
        Telemetry -->|Historical Metrics| RSEngine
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

The repository organizes core research, experimental datasets, model pipelines, and the unified user interface application:

```
k8sight-locust/
├── README.md                              # Top-level project documentation
├── .gitignore                             # Monorepo ignore rules with whitelisted evaluation artifacts
│
├── ui/                                    # Frontend dashboard and backend API gateway
│   ├── README.md                          # Detailed UI component documentation
│   ├── backend/                           # FastAPI gateway application
│   │   ├── main.py                        # REST API routes (/api/overview, /api/live, /api/rightsizing, etc.)
│   │   ├── config.py                      # Centralized path and environment configuration
│   │   ├── live_pipeline.py               # Live Prometheus querying, ML inference, and sizing pipeline
│   │   └── readers.py                     # Safe CSV and JSON artifact readers
│   └── frontend/                          # React 18 / Vite single-page application
│       ├── package.json                   # Frontend dependencies (React, Vite, React Router)
│       ├── vite.config.js                 # Vite development build configuration
│       ├── index.html                     # Application HTML entrypoint
│       └── src/                           # UI views (Overview, Monitoring, ML Analysis, Right-Sizing, etc.)
│
├── classifier_output_v1/                  # Validated classifier evaluation artifacts
│   ├── README.md                          # Classifier methodology and results
│   ├── workload_classifier.joblib         # Serialized Logistic Regression model
│   ├── metrics.json                       # Train/test metrics, confusion matrix data, and validation scheme
│   ├── confusion_matrix.png               # Graphical confusion matrix
│   └── feature_weights.csv                # Model feature coefficients
│
├── forecast_output_v1/                    # Validated CPU forecaster evaluation artifacts
│   ├── README.md                          # Forecasting methodology and walk-forward results
│   ├── forecasters.joblib                 # Serialized time-series forecasting models
│   ├── metrics.json                       # Multi-horizon MAE/RMSE results per workload class
│   └── forecast_vs_actual.png             # Graphical forecast trajectory vs actual telemetry
│
├── baseline_comparison_output_v3/         # Multi-baseline right-sizing comparison artifacts
│   ├── README.md                          # Fidelity audit comparing Static, K8sight, KRR, and VPA
│   ├── baseline_comparison.json           # Structured multi-baseline recommendation matrix
│   ├── baseline_comparison.csv            # Tabular multi-baseline recommendation matrix
│   └── krr_offline_evaluation.json        # Robusta KRR configured strategy offline evaluation
│
├── dataset_schema_v1/                     # Experimental datasets and run acceptance framework
│   ├── acceptance_records/                # Validated run metadata records
│   ├── training_datasets/                 # Curated train/test CSV datasets and split mappings
│   └── phase_aware_windows.py             # Feature window extraction excluding pre/post phases
│
├── experiment_kit/                        # Automated workload orchestration framework
│   ├── orchestrator.py                    # Experiment coordinator
│   ├── runner.py                          # Locust execution wrapper
│   └── collector/                         # Telemetry collectors and run validators
│
├── monitoring/                            # Cluster observability manifests
│   └── prometheus/                        # Prometheus deployment, RBAC, and scrape configuration
│
├── locustfile.py                          # Multi-pattern Locust workload generator
├── locustfile_*.py                        # Pattern-specific Locust load profiles
├── locust-*-job.yaml                      # Kubernetes Job manifests for running Locust in-cluster
│
├── train_workload_classifier.py           # Classifier training and evaluation script
├── forecast_workload.py                   # Walk-forward forecaster training and evaluation script
├── right_sizing_engine.py                 # Pattern-aware right-sizing decision engine
└── compare_right_sizing_baselines.py      # Baseline comparison harness (Static, KRR, VPA)
```

> **Note on Generated and Local-Only Output Directories**: Folders and artifacts generated dynamically during offline pipeline runs (such as `right_sizing_output_v1/`, unapproved experiment scratch data, and virtual environments `.venv/`) are excluded from version control by `.gitignore`. In contrast, existing published benchmark records under `run_records/` and validated evaluation outputs in `baseline_comparison_output_v3/` remain part of the repository history; temporary or unapproved experimental outputs are kept local and excluded.

---

## Research and Evaluation

All reported evaluation figures reflect the verified experimental artifacts produced across 15 accepted Day 4–5 benchmark runs partitioned using a **stratified run-level train/test split** (10 train runs, 5 held-out test runs; zero run overlap).

### Workload Classification

Workload pattern classification maps 8-sample (120-second) telemetry windows into one of five traffic patterns.

- **Model Selection**: Multi-class **Logistic Regression** was selected over Random Forest following the parsimony principle (Occam's razor: macro-F1 difference $< 0.02$, favoring the simpler, interpretable model).
- **Held-Out Test Accuracy**: **75.0%** (36 of 48 windows correctly classified across 5 independent test runs).
- **Macro-Averaged F1-Score**: **0.735** (vs. 0.153 for dummy stratified baseline).
- **Balanced Accuracy**: **75.8%**.
- **Per-Class Held-Out Test Recall**:
  - `increasing`: **100.0%** (9/9 windows)
  - `periodic`: **90.0%** (9/10 windows)
  - `random_spike`: **88.9%** (8/9 windows)
  - `spike`: **70.0%** (7/10 windows)
  - `stable`: **30.0%** (3/10 windows)
- **Known Limitation**: Stable pattern recall (30%) is constrained by data availability (only two accepted stable runs exist in the dataset: one in train, one in test).

### CPU Demand Forecasting

Forecasting is evaluated via run-level walk-forward testing over active workload phases, predicting CPU millicores across four 15-second steps (15s, 30s, 45s, and 60s).

- **60-Second Horizon (Step 4 alone, N = 28)**:
  - **K8sight Pooled MAE**: **59.90 mCPU**
  - **Naive Baseline MAE**: **95.87 mCPU**
  - **Error Reduction**: **37.5%** over naive baseline
- **Pooled Four-Horizon Trajectory (Steps 1–4, N = 112)**:
  - **K8sight Pooled MAE**: **60.34 mCPU**
  - **Naive Baseline MAE**: **83.84 mCPU**
  - **Error Reduction**: **28.0%** over naive baseline
  - **Pooled RMSE**: **77.55 mCPU** (vs. Naive: 104.07 mCPU)
- **Selected Models by Pattern**:
  - `increasing`: **Drift model** (MAE: 70.10 mCPU vs. Naive: 116.14 mCPU)
  - `periodic`: **Seasonal Naive** (MAE: 27.96 mCPU vs. Naive: 99.25 mCPU)
  - `stable`: **Naive model** (MAE: 53.83 mCPU)
  - `spike`: **Naive model** (MAE: 101.68 mCPU)
  - `random_spike`: **Naive model** (MAE: 47.61 mCPU)
- **Memory Forecasting**: **Not implemented**. Memory demand does not follow cyclic or lead-time dynamics in this workload; memory right-sizing utilizes empirical historical percentiles ($P_{90}$ and $P_{99}$) with safety headroom.

### Right-Sizing and Baseline Comparison

Recommendations are evaluated for `php-apache` (`hpa-example`) across patterns and benchmarked against standard industry baselines:

| Workload Pattern | Baseline Tool | Evaluation Mode | CPU Req (m) | CPU Lim (m) | Mem Req (Mi) | Mem Lim (Mi) | Δ CPU Req | Δ Mem Req |
|:---|:---|:---|---:|---:|---:|---:|---:|---:|
| *Any* | **Static Baseline** | Deployed Configuration | 200 | 500 | 64 | 128 | Baseline | Baseline |
| `stable` | **K8sight** | Forecast-informed | 680 | 890 | 25 | 25 | +240.0% | -60.9% |
| `increasing` | **K8sight** | Forecast-informed | 660 | 860 | 25 | 30 | +230.0% | -60.9% |
| `periodic` | **K8sight** | Forecast-informed | 580 | 760 | 40 | 45 | +190.0% | -37.5% |
| `spike` | **K8sight** | Forecast-informed | 560 | 730 | 50 | 55 | +180.0% | -21.9% |
| `random_spike` | **K8sight** | Forecast-informed | 570 | 750 | 35 | 40 | +185.0% | -45.3% |
| `increasing` | **Robusta KRR** | Configured Strategy ($P_{95}$, 100Mi floor) | 501 | Unset | 100 | 100 | +150.5% | +56.2% |
| `periodic` | **Robusta KRR** | Configured Strategy ($P_{95}$, 100Mi floor) | 496 | Unset | 100 | 100 | +148.0% | +56.2% |
| *Quiescent* | **Kubernetes VPA** | Historical Snapshot (Idle Decay) | 25 | 250 | 262 | Unset | -87.5% | +309.4% |

#### Comparison Methodology and Baseline Scope

- **Static Baseline**: Represents the reference deployed Kubernetes resource configuration during the benchmark runs (200m CPU request, 500m CPU limit, 64Mi memory request, 128Mi memory limit).
- **Robusta KRR**: Evaluated via an **offline configured evaluation** applying KRR's simple strategy equations ($P_{95}$ CPU request, peak memory + 15% buffer) and runner settings (`--cpu_min_value=10m`, `--memory_min_value=100Mi`) directly over active test telemetry windows.
- **Kubernetes VPA**: Derived from a **historical recommendation snapshot** captured across 14 days of quiescent cluster operation (Oct 12–27, 2026), demonstrating VPA's idle-decay behavior where recommendations decay to low floors during inactive periods.
- **Scope Disclaimer**: Baseline coverage and evaluation modes differ across tools (Static reflects deployed configuration, KRR reflects offline active-window evaluation, and VPA reflects historical quiescent snapshots). **These comparisons benchmark sizing heuristics and must not be interpreted as complete or concurrent live cluster integrations.**

*Key Sizing Findings*:
- Deployed static CPU requests (200m) significantly under-provision CPU under heavy traffic shapes, risking throttling. K8sight increases CPU requests to match forecast peak demand.
- Static memory allocations (64Mi/128Mi) over-provision memory for `php-apache` (which consumes $< 40$ MiB); K8sight safely downsizes memory requests.
- Robusta KRR was evaluated using its configured runner profile with a `--memory_min_value=100Mi` floor. While this floor is configurable via KRR CLI flags and not a universal limitation of the tool itself, the tested configuration demonstrates how static minimum thresholds can over-allocate memory for lightweight microservices consuming under 40 MiB.
- Kubernetes VPA decays requests downward during low-activity intervals, creating vulnerability if traffic spikes immediately after idle periods.

---

## Technology Stack

Documenting only technologies and libraries actively used in this project:

- **Frontend**:
  - React 18 (`react`, `react-dom`)
  - Vite 5 (`vite`, `@vitejs/plugin-react`)
  - React Router DOM 6 (`react-router-dom`)
  - Vanilla CSS with CSS custom properties (theme tokens)
- **Backend API Gateway**:
  - Python 3.10+
  - FastAPI
  - Uvicorn (ASGI server)
- **Machine Learning & Data Science**:
  - `scikit-learn` (Logistic Regression, Random Forest, metrics)
  - `statsmodels` (ARIMA, Holt-Winters, time-series analysis)
  - `pandas` & `numpy` (data manipulation and array processing)
  - `joblib` (model serialization)
  - `matplotlib` (evaluation visualization)
- **Workload Generation & Benchmarking**:
  - Locust (Python load testing, custom `LoadTestShape` curves)
  - Kubernetes Job & Pod manifests (`locust-*-job.yaml`)
- **Observability & Infrastructure**:
  - Kubernetes (single-node development cluster: `desktop-control-plane`)
  - Prometheus (scraping cAdvisor metrics at 15s cadence)
  - Grafana (telemetry dashboarding)
  - Robusta KRR & Kubernetes VPA (offline comparison baselines)

---

## Setup and Execution

### Prerequisites

- Linux or WSL2 (Ubuntu 22.04+ recommended)
- Python 3.10 or higher
- Node.js 18+ and `npm`
- (Optional, for live mode) Local Kubernetes cluster (e.g. Minikube, kind, or Docker Desktop) with Prometheus listening on port 9090

### Backend Gateway Setup

The repository does not bundle a pre-generated `requirements.txt`. Python dependencies are installed using `pip`.

#### 1. Minimum Installation (Backend Gateway Only)
To run the FastAPI backend gateway to serve pre-computed evaluation artifacts and historical baseline data:

```bash
cd ui/backend

# Install minimum gateway requirements
pip install fastapi uvicorn

# Start the FastAPI server (pointing K8SIGHT_DATA_DIR to repository root)
K8SIGHT_DATA_DIR=$(pwd)/../.. uvicorn main:app --reload --port 8000
```

Verify backend health:
```bash
curl http://localhost:8000/api/health
curl http://localhost:8000/api/overview
```

#### 2. Full Installation (Live ML Pipeline & Cluster Inspection)
If executing the live telemetry pipeline (`live_pipeline.py`) or querying cluster state directly via the Kubernetes client:

```bash
# Data science and ML packages used by live pipeline and offline scripts
pip install pandas numpy scikit-learn statsmodels joblib matplotlib

# Optional: Kubernetes client for live cluster node/pod discovery
pip install kubernetes
```

### Frontend Setup

```bash
# Navigate to the frontend directory
cd ui/frontend

# Install node dependencies
npm install

# Configure environment variables (points to http://localhost:8000 by default)
cp .env.example .env

# Start the Vite development server
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) in your browser. For detailed view documentation, refer to the [UI README](ui/README.md).

### Offline ML and Comparison Pipelines

The offline ML training and evaluation scripts can be executed directly from the repository root:

```bash
# Train and evaluate the workload classifier
python3 train_workload_classifier.py

# Train and evaluate multi-horizon CPU forecasters
python3 forecast_workload.py

# Generate right-sizing recommendations across patterns
python3 right_sizing_engine.py

# Run the multi-baseline comparison harness (Static, K8sight, KRR, VPA)
python3 compare_right_sizing_baselines.py
```

---

## Limitations and Future Work

K8sight is a **research prototype** and proof-of-concept. It is not currently intended for automated production deployment.

### Current Limitations

1. **Demonstrated Workload Scope**: Evaluated exclusively on `php-apache` (container `hpa-example`) in the `default` namespace on a single-node cluster (`desktop-control-plane`). Multi-workload and multi-cluster generalization has not been established.
2. **No Memory Forecasting**: Forecasters only predict CPU demand. Memory right-sizing relies on historical $P_{90}$ and $P_{99}$ percentiles.
3. **Forecast Horizon**: The forecasting window is limited to 60 seconds (four 15-second steps). Medium- or long-term horizons (15–60 minutes) are not currently supported.
4. **Stable Pattern Sample Size**: The dataset contains only two accepted stable runs (19 total windows), resulting in low held-out test recall (30%) for the `stable` class.
5. **Advisory Application**: K8sight does not automatically mutate Kubernetes deployment specifications. Recommendations must be manually reviewed and applied by cluster operators.
6. **CFS Throttling Visibility**: CFS quota throttling metrics were not captured during initial experiment runs; throttling analysis remains unverified.

### Future Work

- [ ] Implement multi-step memory working set forecasting.
- [ ] Expand dataset collection to additional benchmark microservices (e.g., Redis, Node.js, Go microservices).
- [ ] Extend forecast horizon to 15-minute and 1-hour lead times for predictive horizontal autoscaling.
- [ ] Collect additional stable and mixed-workload runs to improve class balance and recall.
- [ ] Implement an optional Kubernetes Admission Controller / Operator for automated or policy-gated recommendation application.
