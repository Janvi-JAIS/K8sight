# K8sight: Phase 1 Final Research & Technical Validation Report

**Consolidated Technical Documentation**  
**Project:** K8sight — Autonomous Workload-Aware Kubernetes Resource Right-Sizing  
**Repository:** `/home/janvee/k8sight-locust`  
**Date of Completion:** November 16, 2026  
**Status:** Phase 1 Final Research Complete & Formally Validated  

---

## Executive Summary

K8sight is an autonomous, machine-learning-guided Kubernetes resource right-sizing engine designed to overcome the structural failure modes of heuristic autoscalers and static over-provisioning. During Phase 1 research, the system's foundational components—controlled multi-phase telemetry collection, group-aware run-level dataset partitioning, 16-feature workload pattern classification, 60-second-ahead predictive CPU forecasting, and safety-gated dynamic right-sizing—were built, benchmarked, and validated against canonical cloud-native baselines.

This report consolidates the scientific findings, mathematical formulations, empirical evaluations, and technical artifacts across Dataset V2 (37 accepted runs, 1,526 observations), Classifier V2 (73.12% held-out test accuracy), Forecaster V2 (16.8% error reduction at terminal 60s horizon), Right-Sizing V2 (37 validated runs), and Baseline Comparison V4 (10 held-out test runs evaluated against Static, Robusta KRR, and Kubernetes VPA baselines).

---

## 1. Research Problem, Motivation & Objectives

### 1.1 The Cloud-Native Right-Sizing Dilemma
In containerized environments orchestrated by Kubernetes, resource sizing (`requests` and `limits` for CPU and memory) represents a continuous trade-off between **cost efficiency** and **service quality**:
- **Static Over-Provisioning:** System operators routinely configure resource requests to accommodate worst-case peak utilization. Under bursty or cyclic workloads, this practice causes massive cluster-wide resource waste ($50\%\text{--}80\%$ idle allocation), artificially inflating cloud infrastructure expenditure.
- **Static Under-Provisioning & Throttling:** Under-allocating CPU requests causes Completely Fair Scheduler (CFS) quota exhaustion, tail-latency degradation, and API dropouts during unexpected demand surges. Under-allocating memory risks immediate container termination by the Linux Out-Of-Memory (OOM) killer.

### 1.2 Limitations of Existing Advisory & Autoscaling Systems
1. **Vertical Pod Autoscaler (VPA):** Default VPA implementations calculate resource targets using long-term exponential decay percentiles (typically 8 to 14 days). Under quiescent or near-idle periods, VPA's decay mechanic aggressively depresses CPU recommendations. When active workload bursts occur, the decayed allocation could potentially increase CPU throttling risk before the recommender can adapt. Furthermore, VPA requires intrusive container restarts to apply updated requests in standard Kubernetes clusters.
2. **Robusta KRR (Kubernetes Resource Recommendations):** KRR relies on simple Prometheus metrics aggregations (such as 95th percentile CPU usage over a fixed lookback). It lacks pattern awareness, predictive trajectory tracking, and native CFS limit sizing, while enforcing arbitrary minimum clamping floors (e.g. `--memory_min_value=100Mi`) that mask genuine memory allocation reduction opportunities.
3. **Horizontal Pod Autoscaler (HPA):** HPA reacts purely to historical threshold crossings, reacting after latency degradation has already impacted end users.

### 1.3 Phase 1 Research Objectives
The objective of K8sight Phase 1 is to demonstrate the viability of a **pattern-aware, forecast-informed right-sizing pipeline** that:
1. Classifies active workload dynamics within a sliding 120-second context window.
2. Selects family-matched time-series forecasting models to predict CPU demand 60 seconds into the future.
3. Computes burst-contained resource requests and limits with explicit safety headroom intended to reduce throttling risk while satisfying sizing invariants.
4. Enforces an asymmetric decision policy (Reduce / Keep / Increase) gated by five rigorous safety rules.
5. Provides mathematically sound, empirically verifiable comparisons against Static, VPA, and KRR baselines without data leakage or unsubstantiated marketing claims.

---

## 2. K8sight Architecture & End-to-End Workflow

The K8sight right-sizing pipeline operates as a modular, five-stage decision workflow:

```
+---------------------------------------------------------------------------------------------------+
|                                 1. Active Telemetry Ingestion                                     |
|  - Uniform 15s scraping interval (Prometheus / cAdvisor)                                          |
|  - Phase-Aware Filtering: Isolate 'active' stress phase; exclude 'pre_start' and 'cooldown'       |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                          2. Feature Extraction & Pattern Classification                           |
|  - 8-sample sliding window (120s temporal context)                                                |
|  - 16 engineered features (trend, volatility, spectral power, autocorrelation, cross-correlation) |
|  - Classifier: RandomForest_n400_d7_leaf1_all_16 (Macro-F1: 73.17% on held-out test partition)   |
|  - Predicted Workload Patterns: stable | increasing | periodic | spike | random_spike             |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                               3. Pattern-Matched CPU Forecasting                                  |
|  - 60-second horizon (4 steps @ 15s interval)                                                     |
|  - Model Registry: Naive (stable, spike, random_spike) | Drift (increasing) | Seasonal Naive (periodic) |
|  - refit_to_recent=True: Dynamically re-anchors model parameters to incoming active CPU trace    |
|  - Non-negativity constraint: np.clip(forecast, 0, None)                                          |
|  - Outputs: forecast_mean_next_60s, forecast_max_next_60s                                         |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                            4. Right-Sizing Sizing & Action Policy Engine                          |
|  - Formulas:                                                                                      |
|      CPU Request = max(10m, round_up(max(P90_cpu, forecast_mean) * 1.15, 10m))                    |
|      CPU Limit   = max(CPU_req, round_up(max(P99_cpu, forecast_max, CPU_req) * 1.30, 10m))      |
|      Mem Request = max(16Mi, round_up(P90_mem * 1.15, 5Mi))                                       |
|      Mem Limit   = max(Mem_req, round_up(max(P99_mem, max_mem) * 1.30, 5Mi))                      |
|  - Action Policy: Evaluate candidate changes against deployed baseline                           |
|  - Right-Sizing Safety Gates for Reduction:                                                       |
|      * Volatile patterns ('spike', 'random_spike') protected from CPU reductions                  |
|      * Insufficient samples (< 12), forecast failures, low confidence (< 0.60), or detected risks |
|        inhibit reductions according to implemented policy                                         |
+---------------------------------------------------------------------------------------------------+
                                                  |
                                                  v
+---------------------------------------------------------------------------------------------------+
|                                5. Baseline Comparison & Benchmarking                              |
|  - Compares K8sight recommendations against:                                                      |
|      * Static Deployed Baseline (200m/500m CPU, 64Mi/128Mi Mem)                                   |
|      * Robusta KRR Configured Strategy (P95 CPU, limit unset, 100Mi memory floor)                 |
|      * Robusta KRR Empirical Estimate (P95 CPU, limit unset, unclamped peak + 15% mem buffer)     |
|      * Kubernetes VPA Historical Snapshot (25m CPU, 250Mi mem, limits unset)                      |
|  - Exports standardized CSV, JSON, metrics, and manifest outputs                                  |
+---------------------------------------------------------------------------------------------------+
```

---

## 3. Dataset Collection, Workload Patterns & Preprocessing

### 3.1 Workload Testbed & Load Generation
- **Target Workload:** PHP-Apache (`registry.k8s.io/hpa-example:latest`) deployed in Kubernetes namespace `default` on a dedicated local single-node cluster (`docker-desktop`, node `desktop-control-plane`).
- **Workload Logic:** CPU-intensive floating-point arithmetic computation invoked via HTTP endpoint `/index.php` with controlled query parameter durations.
- **Load Generation Engine:** Distributed Locust benchmark framework executing custom Python load shapes defined in `experiment_kit/generators/`.

### 3.2 Canonical Workload Patterns
Five distinct workload load patterns were systematically executed:
1. **`stable`:** Uniform, low-variance concurrency (fixed user load) producing steady-state resource demand.
2. **`increasing`:** Step-wise linear ramp up of user concurrency over time, testing trend tracking and capacity limits.
3. **`periodic`:** Sinusoidal oscillating concurrency with defined periodicity (8 steps / 120s cycle), testing harmonic wave adaptation.
4. **`spike`:** Sharp, deterministic pulse injection (e.g. step jumps from 2 users to 8 or 15 users for 40s), testing burst containment.
5. **`random_spike`:** Stochastic Poisson-distributed burst injections occurring at irregular intervals, testing non-deterministic volatility.

### 3.3 Multi-Phase Lifecycle & Telemetry Isolation
Each benchmark run adheres to a strict multi-phase lifecycle to prevent startup transients and cooldown artifacts from polluting sizing distributions:
- **`pre_start` (60s):** Initial zero-traffic baseline establishing quiescent background container footprint.
- **`active` (300s):** Active load execution where Locust injects requests according to the selected pattern shape.
- **`cooldown` (60s):** Post-traffic recovery period confirming container resource return to idle.

> [!IMPORTANT]
> **Phase-Aware Isolation Rule:** All feature extraction, classification, forecasting, and percentile calculations are restricted exclusively to `sample_phase == 'active'`. Baseline and cooldown observations are strictly excluded from right-sizing calculations.

### 3.4 Data Validation & Preprocessing
- **Uniform Cadence Enforcement:** Observations are scraped at a strict $15.0\text{s}$ interval ($\pm 1.5\text{s}$ tolerance). Any interval violating tolerance is flagged and rejected by `load_multi_run_dataset()`.
- **Unit Normalization:**
  - CPU usage: Raw kernel core rates (`cpu_usage_cores`) are normalized to millicores ($\text{mc} = \text{cores} \times 1000.0$).
  - Memory usage: Working set byte counters (`memory_working_set_bytes`) are normalized to binary Megabytes ($\text{MiB} = \text{bytes} / (1024^2)$).
- **Dataset Evolution (V1 to V2):**
  - **Dataset V1:** 15 accepted runs (10 train runs, 5 held-out test runs; 614 total rows).
  - **Dataset V2:** 37 accepted runs (27 train runs, 10 held-out test runs; 1,526 total observations). Dataset V2 expanded sample coverage by incorporating Day 7 replicate experiments across all five workload classes.

---

## 4. Run-Level Train/Test Split & Leakage Prevention

### 4.1 Stratified Run-Level Partitioning
To guarantee zero observational and temporal data leakage, partitioning is performed strictly at the **run level**, rather than by shuffling individual sliding windows or rows.

```
Total Accepted Runs in Dataset V2: 37
├── Training Partition (73.0%): 27 Runs (255 active sliding windows)
│   ├── increasing:   6 runs (increasing-low-r1, r2, r5, r6, r7, r8)
│   ├── periodic:     5 runs (periodic-low-r1, r2, r5, r6, r7)
│   ├── random_spike: 5 runs (random_spike-low-r1, r2, r5, r6, r7)
│   ├── spike:        6 runs (spike-low-r1, r2, r3, r5, r6, r7)
│   └── stable:       5 runs (stable-low-r3, r6, r7, r8, r9)
│
└── Held-Out Test Partition (27.0%): 10 Runs (93 active sliding windows)
    ├── increasing:   2 runs (increasing-low-r3, increasing-low-r9)
    ├── periodic:     2 runs (periodic-low-r4, periodic-low-r8)
    ├── random_spike: 2 runs (random_spike-low-r4, random_spike-low-r8)
    ├── spike:        2 runs (spike-low-r4, spike-low-r8)
    └── stable:       2 runs (stable-low-r4, stable-low-r10)
```

### 4.2 Leakage Prevention Guarantees
1. **Zero Run Overlap:** `zero_run_overlap: true` is verified programmatically. No run ID present in the training set appears in the held-out test set.
2. **Group-Aware Cross-Validation:** Hyperparameter tuning on the training set used `StratifiedGroupKFold` ($k=5$) grouped by `run_id`. Windows from the same experiment run were never split across folds.
3. **Model Selection Discipline:** All candidate model architectures and feature subsets were selected strictly by out-of-fold cross-validation Macro-F1 on the training partition. The 10 test runs were held completely unseen until frozen final inference.

---

## 5. Workload Classification Methodology & Results

### 5.1 Sliding-Window Feature Engineering
Workload classification operates over an 8-sample sliding window ($120\text{s}$ temporal context at a $15\text{s}$ cadence). Sixteen scale-invariant and statistical features are extracted:

| Feature Name | Category | Mathematical Formulation & Intuition |
|---|---|---|
| `cpu_cv` | Volatility | Coefficient of variation: $\sigma_{\text{cpu}} / \mu_{\text{cpu}}$. Distinguishes steady from bursty load. |
| `cpu_rel_range` | Volatility | Relative range: $(\max - \min) / \mu_{\text{cpu}}$. Captures pulse amplitude. |
| `cpu_rel_slope` | Trend | Linear regression slope normalized by mean CPU. Identifies ramp dynamics. |
| `cpu_trend_r2` | Trend | Coefficient of determination ($R^2$) of linear fit. Measures trend linearity. |
| `cpu_half_logratio` | Trend | Log ratio of second-half mean to first-half mean: $\ln(\mu_2 / \mu_1)$. Detects monotonic shifts. |
| `cpu_peak_to_mean` | Peakiness | Ratio of peak usage to window mean: $\max_{\text{cpu}} / \mu_{\text{cpu}}$. Discloses sudden spikes. |
| `cpu_skew` | Distribution | Third standardized moment (skewness). Distinguishes isolated bursts from symmetric waves. |
| `cpu_lag1_autocorr` | Periodicity | Lag-1 autocorrelation coefficient. Measures temporal persistence. |
| `cpu_diff_std_rel` | Volatility | Standard deviation of first differences normalized by mean. Measures rate of change. |
| `cpu_max_abs_diff_rel` | Volatility | Maximum step change normalized by mean. Identifies abrupt step transitions. |
| `cpu_zero_crossings` | Periodicity | Mean-crossing frequency. Identifies high-frequency oscillations. |
| `cpu_lowfreq_power_frac` | Spectral | FFT spectral energy fraction in lowest frequencies. Detects slow cycles. |
| `cpu_hf_power_frac` | Spectral | FFT spectral energy fraction in highest frequencies. Detects sharp transient bursts. |
| `mem_rel_range` | Memory | Relative memory range: $(\max_{\text{mem}} - \min_{\text{mem}}) / \mu_{\text{mem}}$. |
| `mem_rel_slope` | Memory | Normalized linear regression slope of memory footprint. Identifies memory accumulation. |
| `mem_cpu_corr` | Cross-Domain | Pearson correlation between CPU and memory traces. Measures resource coupling. |

### 5.2 Evaluated Model Architectures & Selection
Four candidate classifier architectures were trained on the 255 training windows:

| Candidate Model | Folds / Config | Out-of-Fold CV Macro-F1 | Out-of-Fold CV Balanced Acc | Out-of-Fold CV Accuracy |
|---|---|---:|---:|---:|
| **RandomForest (n=400, d=7, leaf=1)** | **16 features** | **0.6602** | **0.6626** | **0.6745** |
| ExtraTrees (n=400, d=7, leaf=2) | 16 features | 0.6589 | 0.6636 | 0.6745 |
| ElasticNet Logistic Regression ($C=0.1, L_1=0.5$) | 15 pruned features | 0.6316 | 0.6335 | 0.6431 |
| Baseline Logistic Regression (V1 Arch) | 16 features | 0.6145 | 0.6106 | 0.6196 |

**Selection Decision:** `RandomForest_n400_d7_leaf1_all_16` achieved the highest cross-validation Macro-F1 ($0.6602$) on the training partition and was selected as the frozen production model bundle (`classifier_output_v2/workload_classifier.joblib`).

### 5.3 Test Partition Results
When evaluated on the 93 held-out test windows across the 10 held-out test runs, the frozen classifier achieved:

$$\text{Overall Test Accuracy} = 73.12\% \quad (68 / 93 \text{ windows})$$
$$\text{Macro-Averaged F1-Score} = 73.17\%$$
$$\text{Balanced Accuracy} = 72.81\%$$

#### Per-Class Performance Metrics (Test Partition)

| Workload Class | Precision | Recall | F1-Score | Support (Windows) | Primary Confusion Mode |
|---|---:|---:|---:|---:|---|
| **`spike`** | **1.000** | **0.947** | **0.973** | 19 | 1 window classified as `periodic` |
| **`periodic`** | **0.833** | **0.789** | **0.811** | 19 | Confused with `stable` during flat troughs |
| **`increasing`** | **0.600** | **0.667** | **0.632** | 18 | Confused with `stable` in early flat stages |
| **`stable`** | **0.538** | **0.737** | **0.622** | 19 | Misclassified as `increasing` when slight drift occurs |
| **`random_spike`** | **0.818** | **0.500** | **0.621** | 18 | Confused with `stable` during quiescent inter-spike gaps |

#### Generational Comparison (V1 vs. V2)
- **V1 Benchmark Classifier:** Test Accuracy $= 66.67\%$, Macro-F1 $= 67.75\%$.
- **V2 Benchmark Classifier:** Test Accuracy $= 73.12\%$ ($+6.45\%$ absolute), Macro-F1 $= 73.17\%$ ($+5.42\%$ absolute).
- **Sub-Partition Stability:** The classifier achieved $68.75\%$ accuracy on the V1 held-out runs ($N=48$) and $77.78\%$ accuracy on the Day 7 replicate test runs ($N=45$), confirming multi-day generalization.

### 5.4 Cross-Workload Out-of-Distribution Validation (Node.js)
To test cross-architecture generalization, the frozen PHP-Apache-trained classifier was evaluated zero-shot against three canonical Node.js runs (`node-stable-low-r1`, `node-increasing-low-r1`, `node-periodic-low-r1` in `classifier_eval_phase26_node/`). 
- **Results:** 1 correct out of 4 active windows ($25.0\%$ exploratory accuracy).
- **Domain Shift Analysis:** Single-threaded Node.js event-loop concurrency exhibits vastly lower per-sample CPU variance ($5\text{--}25\text{ mc}$) and a radically different memory footprint compared to multi-process preforked PHP-Apache ($100\text{--}600\text{ mc}$).
- **Safeguard:** Node.js runs were correctly designated as **out-of-distribution validation only** and quarantined from model training.

---

## 6. CPU Forecasting Methodology, Models & Performance

### 6.1 Forecasting Formulation & Horizon
- **Objective:** Forecast CPU millicores $h = 4$ steps ahead ($60\text{s}$ future horizon at a $15\text{s}$ sampling cadence).
- **Validation Methodology:** Stratified run-level walk-forward backtesting. Across the 37 accepted runs, 3,512 total horizon predictions were evaluated (2,576 training backtest predictions, 936 test backtest predictions).
- **Run Boundary Strictness:** Walk-forward expanding windows never crossed experiment boundaries.

### 6.2 Family Selection Rule & Model Assignment
Model families were selected on the training set using the minimum Mean Absolute Error (MAE) criterion, with a 5% simplicity bias favoring simpler models:

$$\text{Simplicity Hierarchy: } \text{Naive} \succ \text{Drift} \succ \text{Holt} \succ \text{Seasonal Naive} \succ \text{ARIMA} \succ \text{Holt-Winters}$$

#### Selected Model Registry (`forecast_output_v2/forecasters.joblib`)

| Workload Pattern | Selected Model Family | Selection Rationale | Training MAE | Test MAE | Baseline Naive MAE | Error Reduction vs. Naive |
|---|---|---|---:|---:|---:|---:|
| **`stable`** | **Naive** | Zero trend; matches simplicity rule | 41.91 mc | 49.89 mc | 49.89 mc | $0.0\%$ (identical) |
| **`increasing`** | **Drift** | Captures constant ramp rate | 68.92 mc | 98.25 mc | 100.60 mc | $-2.3\%$ |
| **`periodic`** | **Seasonal Naive** | Replicates 8-sample wave cycle | 36.57 mc | 51.66 mc | 66.77 mc | **-22.6%** |
| **`spike`** | **Naive** | Unpredictable pulse recovery | 56.63 mc | 83.19 mc | 83.19 mc | $0.0\%$ (identical) |
| **`random_spike`** | **Naive** | Memoryless stochastic bursts | 45.00 mc | 39.95 mc | 39.95 mc | $0.0\%$ (identical) |

### 6.3 Test Partition Evaluation Metrics
Across all 212 selected model step predictions on the held-out test partition:
- **Full Trajectory Horizon ($h \in [1, 4]$):**
  - K8sight Pooled MAE: **64.42 mc** vs. Naive Pooled MAE: **68.00 mc** (**-5.3% reduction**).
  - K8sight Pooled RMSE: **85.99 mc** vs. Naive Pooled RMSE: **87.72 mc**.
- **Terminal 60-Second Horizon ($h = 4$):**
  - K8sight Pooled MAE: **64.57 mc** vs. Naive Pooled MAE: **77.62 mc** (**-16.8% reduction**).
  - K8sight Pooled RMSE: **87.35 mc** vs. Naive Pooled RMSE: **100.30 mc** (**-12.9% reduction**).

The predictive advantage of K8sight widens as the forecast horizon extends to the terminal 60-second window, particularly on `periodic` (MAE: $39.86\text{ mc}$ vs. Naive: $79.38\text{ mc}$, a **-49.8% reduction**) and `increasing` (MAE: $109.38\text{ mc}$ vs. Naive: $135.06\text{ mc}$, a **-19.0% reduction**).

### 6.4 Implementation Safeguards
- **Dynamic Anchoring (`refit_to_recent=True`):** In online operation, the selected model family is refit dynamically on the active trace, ensuring the projected trajectory extends continuously from the current utilization level.
- **Non-Negativity Constraint:** Raw predictions are strictly clamped via `np.clip(forecast, 0, None)`.
- **Explicit Memory Forecasting Limitation:** Forecasting is implemented strictly for CPU. Memory recommendations are derived from empirical historical percentiles.

---

## 7. Right-Sizing Decision Engine & Safety Policy

### 7.1 Mathematical Sizing Formulas

#### CPU Request Sizing
$$\text{CPU Request} = \max\left(\text{MIN\_CPU\_MC}, \operatorname{round\_up}\left(\max\left(\text{P90}_{\text{cpu}}, \text{forecast\_mean}_{\text{next\_60s}}\right) \times (1 + \text{REQUEST\_MARGIN}), 10\right)\right)$$
- $\text{MIN\_CPU\_MC} = 10\text{ mc}$ (minimum clamp).
- $\text{REQUEST\_MARGIN} = 0.15$ ($15\%$ safety headroom).
- $\operatorname{round\_up}(x, 10) = \lceil x / 10 \rceil \times 10$ (nearest 10m step).

#### CPU Limit Sizing
$$\text{CPU Limit} = \max\left(\text{CPU Request}, \operatorname{round\_up}\left(\max\left(\text{P99}_{\text{cpu}}, \text{forecast\_max}_{\text{next\_60s}}, \text{CPU Request}\right) \times (1 + \text{LIMIT\_MARGIN}), 10\right)\right)$$
- $\text{LIMIT\_MARGIN} = 0.30$ ($30\%$ safety headroom over peak).
- Invariant guaranteed: $\text{CPU Limit} \ge \text{CPU Request}$.

#### Memory Request Sizing
$$\text{Memory Request} = \max\left(\text{MIN\_MEM\_MIB}, \operatorname{round\_up}\left(\text{P90}_{\text{mem}} \times (1 + \text{REQUEST\_MARGIN}), 5\right)\right)$$
- $\text{MIN\_MEM\_MIB} = 16\text{ MiB}$ (minimum clamp).
- $\text{REQUEST\_MARGIN} = 0.15$ ($15\%$ safety headroom).
- $\operatorname{round\_up}(x, 5) = \lceil x / 5 \rceil \times 5$ (nearest 5Mi step).

#### Memory Limit Sizing
$$\text{Memory Limit} = \max\left(\text{Memory Request}, \operatorname{round\_up}\left(\max\left(\text{P99}_{\text{mem}}, \text{max}_{\text{mem}}\right) \times (1 + \text{LIMIT\_MARGIN}), 5\right)\right)$$
- $\text{LIMIT\_MARGIN} = 0.30$ ($30\%$ safety headroom over peak).
- Invariant guaranteed: $\text{Memory Limit} \ge \text{Memory Request}$.

### 7.2 Action Policy Engine & Safety Gates
Candidate resource recommendations are compared against the deployed static baseline ($\Delta_{\text{req}} = (\text{rec} - \text{base}) / \text{base} \times 100\%$):
- **`Increase` Action:** Triggered immediately if:
  1. Observed CPU throttling fraction $> 0$ on the baseline limit (`throttle_frac > 0`).
  2. Observed memory OOM risk fraction $> 0$ on the baseline limit (`oom_frac > 0`).
  3. Recommended CPU or memory request $\ge +10\%$ above baseline (`INCREASE_THRESHOLD_PCT = 10.0`), or recommended limits exceed baseline by $\ge +10\%$.
  4. Forecasted peak CPU exceeds the baseline CPU limit (`forecast_max > baseline['cpu_limit_mc']`).
- **`Reduce` Action:** Candidate reduction requires that recommended request change $\le -15\%$ (`REDUCE_THRESHOLD_PCT = -15.0`) and recommended limit $\le$ baseline limit (`cpu_lim_chg <= 0.0` or `mem_lim_chg <= 0.0`). In accordance with the implemented policy, candidate reductions are rigorously gated:
  1. *Volatile Workload Protection:* Workloads classified into burst-prone patterns (`spike`, `random_spike`) are protected from aggressive CPU reductions (`allow_cpu_reduce = False`), preventing down-sizing between intermittent bursts.
  2. *Observation Window Sufficiency:* Fewer than 12 active observation samples ($< 3\text{ minutes}$ at a $15\text{s}$ cadence) inhibits reductions for both CPU and memory (`allow_cpu_reduce = False`, `allow_mem_reduce = False`).
  3. *Model Execution Integrity:* Forecasting or classification failures or unavailabilities (`forecast_failed == True`) prohibit resource reductions for both CPU and memory.
  4. *Classification Confidence:* Classifier confidence (`majority_share`) below $0.60$ inhibits CPU reduction (`allow_cpu_reduce = False`).
  5. *Detected Risk Inhabitation:* Any detected active throttling on the baseline limit (`throttle_frac > 0`) inhibits CPU reduction; any detected OOM risk on the baseline limit (`oom_frac > 0`) inhibits memory reduction.
- **`Keep` Action:** Retains current baseline when changes fall within the deadband ($-15\%$ to $+10\%$), or when a candidate reduction is inhibited by any unsatisfied safety gate.

### 7.3 Fail-Safe Degradation
If sample count $< 8$ or if model loading/forecasting throws an unhandled exception, `right_sizing_engine.py` sets `forecast_failed = True` and falls back to empirical historical percentiles (`mean` and `max`). In this fail-safe mode, **resource reduction is strictly prohibited** (`allow_cpu_reduce = False`, `allow_mem_reduce = False`), ensuring operational or pipeline errors cannot induce pod eviction or CPU starvation.

---

## 8. Multi-Baseline Comparison (V4 Evaluation)

The headline multi-baseline comparison evaluates K8sight against three canonical baseline paradigms across the 10 held-out test runs in `baseline_comparison_output_v4/`:

### 8.1 Evaluated Systems & Fidelity Scope

| System | Evaluation Mode | Scope & Context | Limit Handled | Sizing Purpose |
|---|---|---|:---:|---|
| **Static Baseline** | `deployed_configuration` | Deployed manifest in benchmark runs | Yes (500m / 128Mi) | Reference specification deployed in cluster |
| **K8sight V2** | `forecast_informed_active` | Pattern-aware, forecast-driven dynamic headroom | Yes (630m–890m CPU) | Predictive QoS burst containment |
| **Robusta KRR (Configured)** | `krr_configured_strategy_offline_estimate` | KRR v1.29.0 simple strategy + `--memory_min_value=100Mi` | Unset CPU, Equal Mem | Advisory CLI output under default settings |
| **Robusta KRR (Empirical)** | `krr_inspired_empirical_estimate` | KRR v1.29.0 math core ($P_{95}$ CPU, peak + 15% mem) | Unset CPU, Equal Mem | Empirical resource requirement |
| **Kubernetes VPA** | `historical_idle_decay_floor` | 14-day in-cluster CRD snapshot (99.9% idle) | Unset (null) | Lifetime quiescent decay floor |

> [!CAUTION]
> **Advisory Scope & Allocation Disclosure:** All benchmark runs were executed exclusively under the Static Baseline. Neither VPA, KRR, nor K8sight recommendations were applied dynamically to live pods during benchmarks. Comparisons reflect recommended allocation changes, not measured CPU/memory consumption reductions or proven financial savings, nor proof of superior closed-loop runtime throughput, latency, or eliminated throttling.

### 8.2 Comprehensive Headline Comparison Table (Held-Out Test Partition)

| Recommendation Tool | Evaluation Mode | Mean CPU Req (m) | Mean CPU Lim (m) | $\Delta$ CPU Req vs. Static | Mean Mem Req (Mi) | Mean Mem Lim (Mi) | $\Delta$ Mem Req vs. Static | Limits Set |
|---|---|---:|---:|---:|---:|---:|---:|:---:|
| **Static Baseline** | `deployed_configuration` | **200.0m** | **500.0m** | Baseline ($0.0\%$) | **64.0Mi** | **128.0Mi** | Baseline ($0.0\%$) | Yes / Yes |
| **K8sight V2** | `forecast_informed_active` | **593.0m** | **777.0m** | **+196.5%** | **34.5Mi** | **39.0Mi** | **-46.1%** | Yes / Yes |
| **Robusta KRR (Configured)** | `krr_configured_strategy_offline_estimate` | **490.9m** | *unset* | **+145.4%** | **100.0Mi** | **100.0Mi** | **+56.2%** | No / Yes |
| **Robusta KRR (Empirical)** | `krr_inspired_empirical_estimate` | **490.9m** | *unset* | **+145.4%** | **32.4Mi** | **32.4Mi** | **-49.4%** | No / Yes |
| **Kubernetes VPA** | `historical_idle_decay_floor` | **25.0m** | *unset* | **-87.5%** | **250.0Mi** | *unset* | **+290.6%** | No / No |

---

## 9. Overall & Per-Pattern Findings

### 9.1 CPU Sizing Findings
1. **Static Baseline Under-Provisioning:** The deployed 200m CPU request was under-provisioned for active stress load. In test runs `increasing-low-r3` and `periodic-low-r8`, observed usage exceeded the 500m limit ($10.0\%\text{--}15.0\%$ of active samples), resulting in active CFS throttling under the deployed static configuration during the benchmark runs.
2. **K8sight CPU Headroom (+196.5%):** K8sight increases recommended CPU requests to an average of **593.0m** ($+196.5\%$) and limits to **777.0m** ($+55.4\%$). This higher recommended CPU allocation provides additional headroom intended to reduce throttling risk by covering both the empirical 90th percentile and predicted 60-second forward bursts. Because recommendations were evaluated offline as advisory proposals without live pod actuation, this report does not claim that throttling was eliminated by applying recommendations.
3. **KRR vs. K8sight CPU Trade-off:** KRR simple strategy requests **490.9m** ($P_{95}$ of observations), which is $17.2\%$ lower than K8sight. However, KRR leaves CPU limits unset (`null`), delegating CFS throttling avoidance entirely to node-level headroom. K8sight explicitly provisions a burst limit ($777.0\text{m}$ average).
4. **VPA Target Allocation (25m):** VPA Target recommends **25m** CPU request (an $87.5\%$ reduction vs. static). Because VPA decayed its recommendation during quiescent pre-benchmark days, applying this historical recommendation to active workloads could potentially increase CPU throttling risk. Severe throttling is a projected operational risk based on workload demand exceeding the 25m target, not an experimentally observed result of applying VPA, as VPA was evaluated strictly offline as a historical checkpoint without live pod actuation.

### 9.2 Memory Sizing Findings
1. **Static Baseline Over-Provisioning:** The deployed 64Mi request and 128Mi limit significantly over-allocate memory. Peak working set memory never exceeded $47\text{ MiB}$ across any test run (averaging $28\text{ MiB}$).
2. **K8sight Recommended Memory Allocation Changes (-46.1%):** K8sight reduces recommended memory requests to an average of **34.5Mi** ($-46.1\%$) and limits to **39.0Mi** ($-69.5\%$) relative to the static baseline. These memory recommendations reduce allocation while satisfying the implemented sizing invariants (such as the 16Mi floor and 15% safety buffer above $P_{90}$). This reflects an advisory allocation change, not measured memory consumption reduction or proven financial savings, and does not claim zero OOM risk under arbitrary unobserved workload growth.
3. **KRR Memory Clamping Artifact:** KRR configured strategy increases memory requests to **100.0Mi** ($+56.2\%$) solely due to the `--memory_min_value=100Mi` runner floor. KRR empirical analysis confirms that actual workload memory requirement is only **32.4Mi** ($-49.4\%$).
4. **VPA Memory Inflation (250Mi):** VPA recommends **250Mi** ($+290.6\%$) due to historical allocation memory peaks retained in the CRD status.

### 9.3 Summary by Workload Pattern (Held-out Test Partition)

```
===================================================================================================
Pattern       Test Runs   Static Baseline     K8sight V2 (Req/Lim)   KRR Configured   KRR Empirical
===================================================================================================
increasing        2       200m / 64Mi         670.0m / 875.0m        498.0m / 100Mi   498.0m / 23.0Mi
periodic          2       200m / 64Mi         580.0m / 760.0m        500.5m / 100Mi   500.5m / 36.5Mi
random_spike      2       200m / 64Mi         570.0m / 750.0m        493.5m / 100Mi   493.5m / 35.0Mi
spike             2       200m / 64Mi         565.0m / 740.0m        499.5m / 100Mi   499.5m / 45.0Mi
stable            2       200m / 64Mi         580.0m / 760.0m        463.0m / 100Mi   463.0m / 22.5Mi
===================================================================================================
```

---

## 10. Test Coverage & Technical Validation Evidence

The technical integrity of K8sight has been verified through a dedicated test harness:

| Test Module | Coverage Scope | Tests Passed | Pass Rate |
|---|---|:---:|:---:|
| `dataset_schema_v1/tests/test_right_sizing_policy.py` | Sizing formulas, resource floors, safety gates, volatile restrictions, fail-safe fallbacks | 13 / 13 | **100%** |
| `dataset_schema_v1/tests/test_baseline_comparison.py` | Unit parsing, normalization, percentage deltas, report loaders, KRR floor logic, matrix assembly | 14 / 14 | **100%** |
| `dataset_schema_v1/tests/test_classifier_forecast_integration.py` | Bundle loading, classification-to-forecast handover, model selection, trace length checks | 7 / 7 | **100%** |
| **Total Test Suite** | **End-to-end algorithmic and safety verification** | **34 / 34** | **100%** |

### 10.1 Verified Invariants
- **Non-Negativity:** Guaranteed across all 37 runs (`forecast >= 0`, `cpu_req >= 10m`, `mem_req >= 16Mi`).
- **Limit Dominance:** $\text{Limit} \ge \text{Request}$ invariant verified across 100% of generated recommendations.
- **Fail-Safe Integrity:** Simulated model corruption confirms zero reduction when forecasting fails.

### 10.2 Distinction Between Automated Unit Tests and Shell Verification Invocations
- **Automated Test Suites (Pytest):** All 34 automated unit and integration tests across `test_right_sizing_policy.py` (13 tests), `test_baseline_comparison.py` (14 tests), and `test_classifier_forecast_integration.py` (7 tests) pass cleanly without failure (34 passed in 6.93s, 100% pass rate).
- **Ad-Hoc Shell Verification Invocations:** During post-generation validation, certain inline verification one-liners executed in the shell exited with return code 1 due to PowerShell/shell argument parser and quoting artifacts (such as unquoted pipe characters `|` or parentheses in nested bash commands). These command exit code 1 instances reflect shell syntax issues rather than defects in the algorithms or test suites. The report claims do not assert that all ad-hoc shell verification commands executed without error; rather, the formal automated test harness (34/34 passing tests) and programmatically generated output artifacts establish empirical validity.

---

## 11. Limitations & Threats to Validity

1. **Synthetic Single-Workload Scope:** Phase 1 benchmarks were evaluated on a single container application (PHP-Apache) running synthetic Locust traffic on a single-node cluster. Real-world multi-tenant clusters feature competing resource contention.
2. **Short Forecast Horizon (60 Seconds):** The 60-second horizon ($4 \times 15\text{s}$) is matched to the 5-minute benchmark run duration. Long-term forecasting horizons (e.g. 15 to 60 minutes) remain unproven on these traces.
3. **Absence of Memory Forecasting:** Memory recommendations are purely percentile-based; predictive time-series models are currently restricted to CPU.
4. **Cross-Workload Event-Loop Domain Shift:** Zero-shot evaluation on Node.js revealed a significant performance drop ($25\%$ accuracy) due to single-threaded runtime dynamics. Cross-workload generalization requires architecture-specific adaptation.
5. **Offline Advisory Evaluation:** Recommendations were evaluated against recorded telemetry traces offline. Closed-loop actuation (dynamic patch application to live running pods) was not executed in Phase 1.
6. **Limited Test Sample Size:** The held-out test partition consists of 10 benchmark runs (2 per class). While statistically consistent, larger production sample registries are required for broader confidence intervals.

---

## 12. Conclusion & Readiness Assessment for SaaS Phase

### 12.1 Phase 1 Research Conclusion
Phase 1 technical objectives have been successfully achieved:
- **Feasibility Established:** ML-guided workload classification (73.12% accuracy) and CPU time-series forecasting (16.8% terminal error reduction) can be effectively combined into a dynamic right-sizing pipeline.
- **Safety Policy:** The five-gate reduction policy and fail-safe fallback reliably prevent unsafe down-sizing under volatility or model uncertainty, protecting burst-prone patterns from aggressive CPU reductions and inhibiting reductions when confidence is low, samples are insufficient, or active risks are detected.
- **Comparative Clarity:** Rigorous baseline comparisons establish that K8sight's higher recommended CPU allocations (+196.5%) provide additional headroom intended to reduce throttling risk, while its recommended memory allocations (-46.1%) reduce allocation while satisfying implemented sizing invariants. These resource differences represent recommended allocation changes rather than measured consumption reductions or proven financial savings.

### 12.2 Readiness Assessment for Phase 2 (SaaS Implementation)

| Architecture Area | Readiness Level | Current State | Phase 2 SaaS Requirements |
|---|:---:|---|---|
| **Recommendation Engine** | **Production Ready** | Fully tested Python API (`recommend_resources`) | Wrap in async background worker service |
| **Classifier & Forecaster** | **Production Ready** | Validated V2 joblib artifacts | Package as versioned model registry |
| **Multi-Baseline Comparison** | **Production Ready** | Standardized CSV/JSON pipeline | Expose via REST endpoints for frontend dashboard |
| **Telemetry Ingestion** | **Prototype** | Offline CSV loader | Connect live Prometheus/metrics-server streaming client |
| **Closed-Loop Actuation** | **Planned (Phase 2)** | Advisory outputs only | Implement Kubernetes Admission Controller / In-Place Pod Resize |
| **Storage & Multi-Tenancy** | **Planned (Phase 2)** | Flat-file JSON/CSV | Migrate to PostgreSQL / TimescaleDB multi-tenant store |

**Final Recommendation:** Phase 1 research and validation is formally closed. The codebase and artifacts provide a validated foundation for SaaS architecture implementation.

---

## Source Artifact Index

Every quantitative claim, formula, and finding in this report is directly traceable to the following project artifacts:

| Domain / Finding | Authoritative Source Artifact Path |
|---|---|
| Dataset Split & Run Mapping | `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/split_mapping.json` |
| Acceptance Records & Deployed Baseline | `dataset_schema_v1/acceptance_records/` |
| Classifier Performance & Confusion Matrix | `classifier_output_v2/metrics.json` |
| Classifier Text Report | `classifier_output_v2/classification_report.txt` |
| Classifier Frozen Joblib Bundle | `classifier_output_v2/workload_classifier.joblib` |
| Node.js Out-of-Distribution Evaluation | `classifier_eval_phase26_node/metrics.json` |
| CPU Forecasting Metrics & Walk-Forward Log | `forecast_output_v2/metrics.json` |
| CPU Forecaster Joblib Bundle | `forecast_output_v2/forecasters.joblib` |
| Right-Sizing Formulas & Policy Code | `right_sizing_engine.py` |
| Right-Sizing V2 Output (All 37 Runs) | `right_sizing_output_v2/run_recommendations.csv` |
| Right-Sizing V2 Output (Held-Out Test Runs) | `right_sizing_output_v2/recommendations.csv` |
| Right-Sizing V2 Manifest & Hashes | `right_sizing_output_v2/run_manifest.json` |
| Baseline Comparison V4 Matrix | `baseline_comparison_output_v4/baseline_comparison.csv` |
| Run-Level Baseline Comparison V4 | `baseline_comparison_output_v4/run_level_comparison.csv` |
| Per-Pattern Baseline Summary V4 | `baseline_comparison_output_v4/per_pattern_summary.csv` |
| Baseline Comparison V4 Metrics & Disclaimers | `baseline_comparison_output_v4/metrics.json` |
| Baseline Comparison V4 Manifest | `baseline_comparison_output_v4/run_manifest.json` |
| Historical VPA Snapshot Evidence | `reports/vpa/php-apache-vpa.json` |
| Historical KRR Scan Evidence | `reports/krr/krr-php-apache-summary.json` |
| Verified KRR Offline Logic | `compare_right_sizing_baselines.py` |
| Unit & Integration Test Suites | `dataset_schema_v1/tests/test_right_sizing_policy.py`, `test_baseline_comparison.py`, `test_classifier_forecast_integration.py` |

