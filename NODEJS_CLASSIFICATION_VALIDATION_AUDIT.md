# K8sight — Node.js Classification Validation Audit (Phase 2)

**Document:** `NODEJS_CLASSIFICATION_VALIDATION_AUDIT.md`  
**Date:** 2026-11-27  
**Audit Scope:** Phase 1 Read-Only Evaluation of Node.js Workload Classification  
**Target Workload:** `validation/node-app` (Container: `node-server`, Node.js 24 Alpine, 100m/200m CPU, 64Mi/128Mi RAM)  
**Reference Model:** Frozen PHP-Apache Workload Classifier V2 (`classifier_output_v2/workload_classifier.joblib`, `RandomForest_n400_d7_leaf1_all_16`)  
**Status:** **READ-ONLY EVALUATION COMPLETE — AWAITING USER APPROVAL**

---

## 1. Executive Summary

Following the successful collector metadata remediation, we investigated whether the existing K8sight classification model can reliably classify the five target Node.js workload patterns (`stable`, `increasing`, `periodic`, `spike`, `random_spike`) using the five reprocessed Phase 2.6 runs.

**Key Findings:**
1. **Model & Feature Inputs:** The frozen classifier takes 16 time-series summary features computed over an 8-sample (120-second) window with a 15-second sampling cadence. Over 58% of tree split decisions depend on four features: `mem_rel_range` (31.45%), `mem_rel_slope` (11.84%), `cpu_rel_slope` (7.70%), and `mem_cpu_corr` (7.17%).
2. **Impact of Recovered Throttling Feature:** `throttled_period_ratio_1m` is **not an input** to the feature extraction pipeline (`extract_window_features`). Recovering this metric has **zero impact on classifier feature inputs** (which remain mathematically identical), though it is critical downstream for right-sizing safety checks.
3. **Severe Cross-Workload Misclassification (Domain Shift):** Zero-shot evaluation of the frozen PHP-Apache model on the Node.js runs yields an exploratory accuracy of only **25.0%** on canonical runs (1 of 4 windows correct) and **14.3%** across all 7 available windows. The model collapses almost entirely to `increasing` (85.7% of windows).
4. **Root Cause of Idle Misclassification:** Idle and near-idle windows are systematically classified as `increasing`. Because the feature pipeline normalizes variance and slope by $\max(\mu, 1.0)$, small sub-millicore noise in idle Node.js containers (e.g., 0.3m to 1.8m fluctuations from garbage collection or metrics scraping) produces inflated relative slopes (`cpu_rel_slope > 0.60`). Decision trees map this directly to `increasing` leaf nodes with high false confidence (80%–92%).
5. **Data Insufficiency for Training/Testing:** The current Node.js evidence base consists of only 5 runs of 120-second active duration, producing only **7 active sliding windows** in total (1 run per pattern). A valid train/test split cannot be constructed:
   - A run-level split leaves test classes with **zero training examples**.
   - A window-level split introduces severe **temporal data leakage** (adjacent sliding windows share 87.5% of their samples).
   - Mixing PHP and Node.js data violates project isolation rules.
6. **Recommendation:** Do not retrain or alter the classifier on the existing 7 windows. Preserve existing models, keep the runtime safety policy in `action: Keep`, and proceed to an empirical multi-run Node.js benchmark campaign (or feature envelope OOD gate) under Path B.

---

## 2. Existing Model Architecture and Feature Inputs

### 2.1 Model Specification
- **Model Bundle:** `classifier_output_v2/workload_classifier.joblib`
- **Algorithm:** Scikit-Learn `RandomForestClassifier` (`n_estimators=400, max_depth=7, min_samples_leaf=1, random_state=42`)
- **Training Source:** `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/` (255 train windows from 27 PHP-Apache runs; 93 test windows from 10 PHP-Apache runs)
- **Target Classes (5):** `stable`, `increasing`, `periodic`, `spike`, `random_spike`
- **Window Parameters:**
  - Window length ($W$): 8 consecutive samples
  - Sampling interval ($\Delta t$): 15 seconds (total window duration = 120 seconds)
  - Stride ($S$): 1 sample (15 seconds forward slide)

### 2.2 Feature Pipeline (`extract_window_features`)
The classifier evaluates exactly **16 summary features** extracted from 1D sequences of CPU (millicores) and memory (MiB):

| Feature Name | Feature Category | Importance in RF V2 | Description / Formula |
|---|---|---|---|
| `mem_rel_range` | Memory | **31.45%** | $(\max(\text{mem}) - \min(\text{mem})) / \max(\mu_{\text{mem}}, 1.0)$ |
| `mem_rel_slope` | Memory | **11.84%** | Linear slope of memory $\times (N-1) / \max(\mu_{\text{mem}}, 1.0)$ |
| `cpu_rel_slope` | CPU trend | **7.70%** | Linear slope of CPU $\times (N-1) / \max(\mu_{\text{cpu}}, 1.0)$ |
| `mem_cpu_corr` | Memory/CPU | **7.17%** | Pearson correlation between CPU and memory |
| `cpu_cv` | CPU variability | **5.82%** | $\sigma_{\text{cpu}} / \max(\mu_{\text{cpu}}, 1.0)$ |
| `cpu_half_logratio` | CPU trend | **5.28%** | $\ln(\mu_{\text{second\_half}} + 1.0) - \ln(\mu_{\text{first\_half}} + 1.0)$ |
| `cpu_rel_range` | CPU variability | **4.87%** | $(\max(\text{cpu}) - \min(\text{cpu})) / \max(\mu_{\text{cpu}}, 1.0)$ |
| `cpu_max_abs_diff_rel` | CPU burstiness | **4.46%** | $\max(|\Delta \text{cpu}|) / \max(\mu_{\text{cpu}}, 1.0)$ |
| `cpu_peak_to_mean` | CPU burstiness | **4.05%** | $\max(\text{cpu}) / \max(\mu_{\text{cpu}}, 1.0)$ |
| `cpu_diff_std_rel` | CPU smoothness | **3.50%** | $\text{std}(\Delta \text{cpu}) / \max(\mu_{\text{cpu}}, 1.0)$ |
| `cpu_lowfreq_power_frac`| CPU spectrum | **3.05%** | Spectral power in bins 1–2 relative to total non-DC power |
| `cpu_hf_power_frac` | CPU spectrum | **3.05%** | Spectral power in bins 3+ relative to total non-DC power |
| `cpu_skew` | CPU shape | **2.79%** | Skewness of CPU distribution |
| `cpu_lag1_autocorr` | CPU smoothness | **2.21%** | Lag-1 autocorrelation of CPU series |
| `cpu_trend_r2` | CPU trend | **1.79%** | Coefficient of determination ($R^2$) of linear fit |
| `cpu_zero_crossings` | CPU oscillation | **0.98%** | Number of mean-crossings in window |

### 2.3 Impact of Recovered Throttling Feature
The recovered metric `throttled_period_ratio_1m` is **not present in `FEATURE_NAMES`** and is **not accepted by `extract_window_features`**. Therefore:
- The input matrix $\mathbf{X}$ to the classifier is **completely unchanged** by the collector remediation.
- The classifier predictions and feature distributions are mathematically identical before and after the metadata fix.
- The utility of `throttled_period_ratio_1m` is downstream in the right-sizing engine and safety policies (`right_sizing_engine.py` limit exceedance checks).

---

## 3. Node.js Dataset and Pattern Distribution

The reprocessed Phase 2.6 Node.js dataset in `dataset_schema_v1/validated_runs_phase26/` contains 5 runs:

| Run Identifier | Pattern | Status | Total Rows | Pre-Start Rows | Active Rows ($N_{\text{active}}$) | Cooldown Rows | Usable Windows ($W=8, S=1$) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-stable-low-r1-2026111401` | `stable` | Canonical | 29 | 9 | **8** (123s) | 12 | **1** (`w1`) |
| `node-increasing-low-r1-20261114` | `increasing` | Canonical | 29 | 8 | **9** (125s) | 12 | **2** (`w1`, `w2`) |
| `node-periodic-low-r1-20261115` | `periodic` | Canonical | 29 | 9 | **8** (125s) | 12 | **1** (`w1`) |
| **Canonical Subtotal** | — | — | **87** | **26** | **25** | **36** | **4 windows** |
| `node-spike-safety8u-r1-20261115` | `spike` | Quarantined | 29 | 8 | **9** (123s) | 12 | **2** (`w1`, `w2`) |
| `node-random-spike-safety8u-r1-20261115` | `random_spike` | Quarantined | 29 | 9 | **8** (122s) | 12 | **1** (`w1`) |
| **Quarantined Subtotal** | — | — | **58** | **17** | **17** | **24** | **3 windows** |
| **Full Total** | — | — | **145** | **43** | **42** | **60** | **7 windows** |

### Critical Sample Size Limitation:
- The active duration was constrained to 120 seconds.
- At a 15-second sampling interval, an 8-sample window requires 120 seconds. An active period of 8 samples yields $8 - 8 + 1 = \mathbf{1}$ window. An active period of 9 samples yields $9 - 8 + 1 = \mathbf{2}$ windows.
- Across the entire repository, there are only **4 canonical active windows** and **3 quarantined active windows**.

---

## 4. Previous Evaluation Results & Domain Shift Collapse

In `classifier_eval_phase26_node/`, the frozen PHP-Apache model was evaluated zero-shot on the Node.js windows:

### 4.1 Window-by-Window Results

| Window ID | Group | True Pattern | Predicted Pattern | Probability Votes: inc / spk / stb / per / rnd | Correct? |
|---|:---:|:---:|:---:|---|:---:|
| `node-stable_w1` | Canonical | `stable` | `increasing` | **0.920** / 0.038 / 0.022 / 0.002 / 0.018 | **No** |
| `node-increasing_w1`| Canonical | `increasing` | `spike` | 0.405 / **0.501** / 0.020 / 0.029 / 0.045 | **No** |
| `node-increasing_w2`| Canonical | `increasing` | `increasing` | **0.513** / 0.343 / 0.020 / 0.048 / 0.076 | **Yes** |
| `node-periodic_w1` | Canonical | `periodic` | `increasing` | **0.587** / 0.151 / 0.045 / 0.140 / 0.076 | **No** |
| `node-spike_w1` | Quarantined | `spike` | `increasing` | **0.885** / 0.028 / 0.088 / 0.000 / 0.000 | **No** |
| `node-spike_w2` | Quarantined | `spike` | `increasing` | **0.875** / 0.038 / 0.088 / 0.000 / 0.000 | **No** |
| `node-random-spike_w1` | Quarantined | `random_spike` | `increasing` | **0.808** / 0.037 / 0.098 / 0.044 / 0.013 | **No** |

### 4.2 Summary Metrics
- **Canonical Accuracy:** $1 / 4 = \mathbf{25.0\%}$
- **Quarantined Accuracy:** $0 / 3 = \mathbf{0.0\%}$
- **Combined Accuracy:** $1 / 7 = \mathbf{14.3\%}$
- **Class Collapse:** **6 out of 7 windows (85.7%)** were predicted as `increasing`.
- **Confidence Inversion Paradox:**
  - Severely misclassified windows were predicted with high confidence: `stable` $\rightarrow$ `increasing` (**92.05%**), `spike` $\rightarrow$ `increasing` (**88.50%**), `random_spike` $\rightarrow$ `increasing` (**80.77%**).
  - The only correctly classified window (`increasing_w2`) had the lowest confidence (**51.28%**).
  - Standard confidence thresholding (e.g., abstaining if confidence $< 0.70$) fails: it would accept the incorrect predictions and reject the correct one.

---

## 5. Root Cause of Misclassification

### 5.1 Why Idle / Quiescent Windows Are Classified as `Increasing`
Live testing in the backend revealed that near-idle runtime produced 34/34 `increasing` classifications. Our diagnostic tests on pre-start and simulated idle traces confirm the underlying mathematical mechanism:
1. **Normalization Denominator Effect:** In `extract_window_features`:
   $$\text{den} = \max(\text{mean}(\text{cpu}), 1.0)$$
   When a workload is near idle, mean CPU is very low ($\sim 0.5\text{m}$ to $1.5\text{m}$), so $\text{den} \approx 1.0$.
2. **Sub-Millicore Noise Amplification:** Normal container background activity (garbage collection cycles, kernel timer ticks, Prometheus cAdvisor scrape requests) causes CPU to fluctuate slightly:
   - For example, in `node-stable` pre-start: CPU fluctuated between $0.31\text{m}$ and $1.95\text{m}$.
   - Because of the small denominator, the calculated relative slope was:
     $$\text{cpu\_rel\_slope} = \frac{\text{slope} \times 7}{\text{den}} = \mathbf{0.676}$$
3. **Training Domain Mismatch:**
   - In PHP-Apache training data, `stable` was evaluated on active traffic with high baselines ($\sim 160\text{m}$ out of 500m). Its training mean `cpu_rel_slope` was **-0.028** (and max was 0.422).
   - Only `increasing` had positive slopes (training mean = **0.469**).
   - A slope of 0.676 is far above the `stable` envelope and directly matches the `increasing` profile.
4. **Absence of an "Idle" Class:** The classifier was trained exclusively on 5 active workload classes. When presented with quiescent telemetry, the decision trees partition feature space orthogonally and route positive slopes into `increasing` leaf nodes.

### 5.2 Single-Threaded Runtime vs. Multi-Process Pre-Forking
- **PHP-Apache:** Handled concurrency across multiple worker processes. Variance was amortized across workers, yielding low variability ($\text{cpu\_cv}$ mean = 0.13, max = 0.38).
- **Node.js:** Operates on a single-threaded V8 event loop. Compute requests block sequentially, creating instantaneous request queuing and step-to-step variance ($\text{cpu\_cv} = 0.41\text{ to }0.81$).
- **Result:** 6 out of the 7 Node.js windows exhibited a `cpu_cv` strictly exceeding the maximum `cpu_cv` observed in the entire 348-window PHP-Apache training distribution.

### 5.3 Lookback Rate Smoothing on Short Traces
cAdvisor metrics rely on Prometheus `rate(container_cpu_usage_seconds_total[1m])`, which calculates a 60-second moving average. When a test transitions from idle ($0.5\text{m}$) to active load at $t=0$, the 60-second filter requires 4 samples (45–60s) to fully ramp up. In a 120-second active test (8 samples), the first half of the window is mechanically ramping, giving all patterns an artificial positive trend.

---

## 6. Evaluation of Train/Test Split, Leakage, and Data Sufficiency

### 6.1 Suitability of Existing Train/Test Split
The existing split in `split_mapping.json` is strictly partitioned across **PHP-Apache runs** (27 train runs, 10 test runs). It contains **zero Node.js runs**.

### 6.2 Impossibility of Valid Train/Test Split on Current Node.js Data
Attempting to construct a train/test split on the existing 5 Node.js runs fails on fundamental methodological grounds:
1. **Run-Level Partitioning (GroupKFold by Run):**
   - There is only **1 run per pattern**.
   - If a run is assigned to the test set, that class has **zero training examples** in the train set. Supervised learning cannot predict classes absent from training.
2. **Window-Level Partitioning (Random Window Split):**
   - For `stable`, `periodic`, and `random_spike`, there is only **1 window each**, so they cannot be split.
   - For `increasing` and `spike`, there are 2 windows each ($W=8, S=1$). Window 1 and Window 2 share 7 out of 8 samples (**87.5% exact sample overlap**).
   - Placing Window 1 in training and Window 2 in testing creates **severe temporal data leakage**, artificially inflating test accuracy while failing generalization.
3. **Mixing PHP and Node.js:**
   - Pooling PHP and Node.js into a shared train/test set violates project isolation rules and masks domain shift.

### 6.3 Data Sufficiency Assessment
- **Is existing data sufficient for cross-validation or training a Node.js classifier?** **NO.** 5 short runs (7 windows) cannot support cross-validation.
- **Is existing data sufficient for an OOD diagnostic audit?** **YES.** The 7 windows definitively prove that zero-shot transfer fails and document the exact mathematical failure modes.

---

## 7. Smallest Valid Evaluation Approach Using Existing Data

Using strictly existing data without launching new Locust runs or retraining, K8sight can implement the following valid evaluation steps:

1. **Feature Envelope Out-of-Distribution (OOD) Gate:**
   - Rather than relying on unreliable tree probability estimates, evaluate a bounding-box or distance-based gate:
     $$\mathbf{x} \in [\min(\mathbf{X}_{\text{train}}), \max(\mathbf{X}_{\text{train}})]$$
   - Since 100% of the Node.js windows violate between 1 and 7 feature bounds, an envelope gate successfully flags all 7 windows as `out_of_distribution`, cleanly abstaining from false-certainty classifications.
2. **Downstream Right-Sizing Safety Verification:**
   - Verify that when the classifier misclassifies a workload as `increasing` (or abstains), the downstream right-sizing engine in `right_sizing_engine.py` remains safe:
     - Under `increasing`, the engine invokes the `drift` forecaster, which projects rising CPU and recommends higher requests/limits, preventing CPU starvation.
     - Under unvalidated workloads, safety rule `action: Keep` blocks unsafe reductions.
   - This ensures that classification failure does not cause production container outages.

---

## 8. Summary Table & Next Implementation Step

| Topic | Audit Finding | Evidence / Status |
|---|---|---|
| **Classifier Model** | Random Forest V2 (`classifier_output_v2/workload_classifier.joblib`) | Frozen PHP-Apache model (255 train windows) |
| **Feature Inputs** | 16 features (`extract_window_features`) | Unaffected by CFS throttling ratio recovery |
| **Node.js Dataset** | 5 runs, 7 active windows | `dataset_schema_v1/validated_runs_phase26/` |
| **Zero-Shot Accuracy** | 25.0% canonical (1/4), 14.3% overall (1/7) | `classifier_eval_phase26_node/metrics.json` |
| **Dominant Failure** | 85.7% collapse to `increasing` | High confidence on errors (80%–92%) |
| **Idle Misclassification** | Small baseline $\implies \text{den}=1.0 \implies$ slope inflated | Verified on pre-start and live telemetry |
| **Train/Test Feasibility**| Impossible on 5 runs (leakage or zero-shot class) | Requires multi-run statistical replication |
| **Safety Guard** | Runtime policy enforces `action: Keep` | Prevents unsafe down-scaling |

### Exact Next Implementation Step
1. Present these read-only findings to the user and await approval.
2. Under Path B Track 1 (once approved):
   - Schedule a multi-run Locust experiment campaign (e.g., 5 runs per pattern $\times$ 5 patterns = 25 runs, 300s–600s active duration) to acquire a statistically powered, non-overlapping dataset.
   - Train a dedicated, isolated Node.js classifier in `classifier_output_node_v1/` without touching PHP reference models.
