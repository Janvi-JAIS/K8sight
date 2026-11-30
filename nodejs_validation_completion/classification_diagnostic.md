# K8sight — Node.js Classification Diagnostic (Read-Only)

**Repository:** `/home/janvee/k8sight-locust`  
**Target Workload:** `validation/node-app` (Node.js 24 Alpine, 100m/200m CPU, 64Mi/128Mi RAM)  
**Evaluated Model:** `classifier_output_v2/workload_classifier.joblib` (`RandomForest_n400_d7_leaf1_all_16`)  
**Training Source:** `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/` (PHP-Apache Stage 1 only; 255 train windows, 93 test windows)  
**Execution Mode:** STRICTLY READ-ONLY DIAGNOSTIC  
**Date:** November 2026  
**Auditor:** Antigravity (Google DeepMind)

---

## 1. Existing Data Inspected

A complete, read-only inspection was conducted across all Node.js run records, validated observation datasets, feature extraction code, and model artifacts:

### 1.1 Run Records & Validated Datasets
1. **Canonical Run 1 (`stable`):**
   - Raw Record: [`run_records/node-stable-low-r1-2026111401/`](file:///home/janvee/k8sight-locust/run_records/node-stable-low-r1-2026111401)
   - Validated Manifest & Observations: [`dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01)
2. **Canonical Run 2 (`increasing`):**
   - Raw Record: [`run_records/node-increasing-low-r1-20261114/`](file:///home/janvee/k8sight-locust/run_records/node-increasing-low-r1-20261114)
   - Validated Manifest & Observations: [`dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01)
3. **Canonical Run 3 (`periodic`):**
   - Raw Record: [`run_records/node-periodic-low-r1-20261115/`](file:///home/janvee/k8sight-locust/run_records/node-periodic-low-r1-20261115)
   - Validated Manifest & Observations: [`dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01)
4. **Quarantined Safety Run 1 (`random_spike`):**
   - Raw Record: [`run_records/node-random-spike-safety8u-r1-20261115/`](file:///home/janvee/k8sight-locust/run_records/node-random-spike-safety8u-r1-20261115)
   - Validated Manifest & Observations: [`dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01)
5. **Quarantined Safety Run 2 (`spike`):**
   - Raw Record: [`run_records/node-spike-safety8u-r1-20261115/`](file:///home/janvee/k8sight-locust/run_records/node-spike-safety8u-r1-20261115)
   - Validated Manifest & Observations: [`dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01/`](file:///home/janvee/k8sight-locust/dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01)

### 1.2 Model & Code Artifacts
- **Production Classifier Bundle:** [`classifier_output_v2/workload_classifier.joblib`](file:///home/janvee/k8sight-locust/classifier_output_v2/workload_classifier.joblib)
- **Feature Importance & Training Summary:** [`classifier_output_v2/feature_importances.csv`](file:///home/janvee/k8sight-locust/classifier_output_v2/feature_importances.csv)
- **Training Dataset Windows (PHP-Apache):** [`dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv`](file:///home/janvee/k8sight-locust/dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv)
- **Feature Window Extraction Logic:** [`train_workload_classifier.py`](file:///home/janvee/k8sight-locust/train_workload_classifier.py#L118-L168)
- **Previous Evaluation Artifacts:** [`classifier_eval_phase26_node/`](file:///home/janvee/k8sight-locust/classifier_eval_phase26_node/) (`README.md`, `metrics.json`, `predictions.csv`, `confusion_matrix.csv`, `classification_report.txt`)

---

## 2. Per-Run Usable-Window Counts

### 2.1 Windowing Parameters & Sequence Constraints
The K8sight Workload Classifier V2 enforces strict temporal windowing:
- **Window Length ($W$):** 8 consecutive samples.
- **Cadence:** Uniform 15-second step ($\Delta t = 15\text{s}$), yielding an observation window of $8 \times 15\text{s} = 120\text{s}$.
- **Stride ($S$):** 1 step (15 seconds forward slide).
- **Phase Isolation Rule:** Windows are constructed strictly within contiguous observations where `sample_phase == 'active'`. Windows must never span into `pre_start` baseline or `cooldown` recovery phases.
- **Window Calculation Formula:**
  $$N_{\text{windows}} = \max\left(0, \left\lfloor \frac{N_{\text{active}} - W}{S} \right\rfloor + 1\right) = \max\left(0, N_{\text{active}} - 7\right)$$

### 2.2 Empirical Window Census

| Run ID | Workload Pattern | Status Group | Total Observed Samples | Pre-Start Samples | Active Phase Samples ($N_{\text{active}}$) | Cooldown Samples | Usable Windows ($W=8, S=1$) | Window Identifiers |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|---|
| `node-stable-low-r1-2026111401` | `stable` | **Canonical** | 29 | 9 | **8** (123s) | 12 | **1** | `node-stable-low-r1-2026111401_w1` |
| `node-increasing-low-r1-20261114` | `increasing` | **Canonical** | 29 | 8 | **9** (125s) | 12 | **2** | `node-increasing-low-r1-20261114_w1`<br>`node-increasing-low-r1-20261114_w2` |
| `node-periodic-low-r1-20261115` | `periodic` | **Canonical** | 29 | 9 | **8** (125s) | 12 | **1** | `node-periodic-low-r1-20261115_w1` |
| **Canonical Subtotal** | — | — | **87** | **26** | **25** | **36** | **4** | **4 active windows** |
| `node-random-spike-safety8u-r1-20261115` | `random_spike` | **Quarantined** | 29 | 9 | **8** (122s) | 12 | **1** | `node-random-spike-safety8u-r1-20261115_w1` |
| `node-spike-safety8u-r1-20261115` | `spike` | **Quarantined** | 29 | 8 | **9** (123s) | 12 | **2** | `node-spike-safety8u-r1-20261115_w1`<br>`node-spike-safety8u-r1-20261115_w2` |
| **Quarantined Subtotal** | — | — | **58** | **17** | **17** | **24** | **3** | **3 active windows** |
| **Full Repository Total** | — | — | **145** | **43** | **42** | **60** | **7** | **7 active windows across 5 runs** |

### 2.3 Why So Few Usable Windows?
1. **Planned Test Duration (120 seconds):**
   The Locust benchmark generator for Node.js was configured with `--run-time 120s`. At a 15-second sampling cadence, 120 seconds generates exactly 8 cAdvisor scrapes (or 9 if timing jitter crosses the start/end second boundary).
2. **Fixed Window Length ($W = 8$):**
   Because $W = 8$, an 8-sample active trace provides exactly $8 - 8 + 1 = 1$ sliding window. A 9-sample active trace provides exactly $9 - 8 + 1 = 2$ sliding windows.
3. **Contrast with Stage 1 PHP-Apache Traces:**
   The training and test runs for PHP-Apache lasted 300 to 600 seconds ($N_{\text{active}} = 20\text{ to }40$ samples), yielding 13 to 33 sliding windows per run. The Node.js runs were designed as short preliminary smoke/validation tests, resulting in an extreme sample-size bottleneck for sliding-window classification.

---

## 3. Canonical Versus Quarantined Diagnostic Findings

In accordance with strict research integrity constraints, **quarantined runs must never be combined into canonical validation benchmarks**. The table below evaluates the frozen model on both groups separately to uncover diagnostic patterns without corrupting canonical metrics.

### 3.1 Canonical Validation Evaluation (3 Runs, 4 Windows)
- **Trained Model:** `RandomForest_n400_d7_leaf1_all_16` (Frozen, 255 PHP-Apache training windows).
- **Target Workload:** `validation/node-app`.

| Window ID | True Class | Predicted Class | Confidence | Correct? | $P(\text{inc})$ | $P(\text{spk})$ | $P(\text{stb})$ | $P(\text{per})$ | $P(\text{rnd})$ |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-stable-low-r1-2026111401_w1` | `stable` | `increasing` | 92.05% | **No** | **0.9205** | 0.0375 | 0.0223 | 0.0015 | 0.0182 |
| `node-increasing-low-r1-20261114_w1` | `increasing` | `spike` | 50.11% | **No** | 0.4047 | **0.5011** | 0.0200 | 0.0292 | 0.0450 |
| `node-increasing-low-r1-20261114_w2` | `increasing` | `increasing` | 51.28% | **Yes** | **0.5128** | 0.3434 | 0.0200 | 0.0478 | 0.0760 |
| `node-periodic-low-r1-20261115_w1` | `periodic` | `increasing` | 58.72% | **No** | **0.5872** | 0.1511 | 0.0450 | 0.1403 | 0.0765 |

#### Canonical Performance Metrics
- **Evaluated Windows:** 4
- **Correct Predictions:** 1 / 4
- **Exploratory Accuracy:** **25.0%** ($0.2500$)
- **Balanced Accuracy:** **16.67%** ($0.1667$ across all 5 classes) / **33.33%** ($0.3333$ across the 3 evaluated classes)
- **Class Breakdown:**
  - `stable`: 0 / 1 correct (Recall: 0.0%)
  - `increasing`: 1 / 2 correct (Recall: 50.0%)
  - `periodic`: 0 / 1 correct (Recall: 0.0%)
  - `spike`: 0 instances present
  - `random_spike`: 0 instances present

---

### 3.2 Quarantined Safety Runs Evaluation (2 Runs, 3 Windows)
These runs were labeled with the suffix `safety8u` because they were executed with conservative user concurrency (4–8 users) to verify cluster safety. They were quarantined from the canonical benchmark to prevent confounding the canonical dataset with non-standard load shapes.

| Window ID | True Class | Predicted Class | Confidence | Correct? | $P(\text{inc})$ | $P(\text{spk})$ | $P(\text{stb})$ | $P(\text{per})$ | $P(\text{rnd})$ |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-random-spike-safety8u-r1-20261115_w1` | `random_spike` | `increasing` | 80.77% | **No** | **0.8077** | 0.0370 | 0.0983 | 0.0438 | 0.0132 |
| `node-spike-safety8u-r1-20261115_w1` | `spike` | `increasing` | 88.50% | **No** | **0.8850** | 0.0275 | 0.0875 | 0.0000 | 0.0000 |
| `node-spike-safety8u-r1-20261115_w2` | `spike` | `increasing` | 87.50% | **No** | **0.8750** | 0.0375 | 0.0875 | 0.0000 | 0.0000 |

#### Quarantined Performance Metrics
- **Evaluated Windows:** 3
- **Correct Predictions:** 0 / 3
- **Diagnostic Accuracy:** **0.0%** ($0.0000$)
- **Class Breakdown:**
  - `random_spike`: 0 / 1 correct (misclassified as `increasing` with 80.8% confidence)
  - `spike`: 0 / 2 correct (both misclassified as `increasing` with 88.5% and 87.5% confidence)

---

### 3.3 Diagnostic Synthesis Across All 7 Available Windows
When viewed side-by-side as diagnostic observations (never pooled into benchmark metrics), a striking systemic failure pattern emerges:
- **Total Windows Evaluated:** 7
- **Predicted as `increasing`:** **6 out of 7 windows (85.7%)**
- **Predicted as `spike`:** **1 out of 7 windows (14.3%)**
- **Predicted as `stable`:** **0 out of 7 windows (0.0%)**
- **Predicted as `periodic`:** **0 out of 7 windows (0.0%)**
- **Predicted as `random_spike`:** **0 out of 7 windows (0.0%)**

The model exhibits severe collapse towards the `increasing` class, regardless of whether the underlying traffic pattern is `stable`, `periodic`, `random_spike`, or `spike`.

---

## 4. Main Causes of Limited Classification Performance

A deep feature-space audit was conducted by extracting all 16 features from the Node.js windows and comparing them directly against the PHP-Apache training distribution ($N=348$ windows in `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv`).

### 4.1 Feature Importance Hierarchy in Random Forest V2
According to `classifier_output_v2/feature_importances.csv`, the model relies overwhelmingly on four primary features:
1. `mem_rel_range`: **31.45%** importance
2. `mem_rel_slope`: **11.84%** importance
3. `cpu_rel_slope`: **7.70%** importance
4. `mem_cpu_corr`: **7.17%** importance
*(These 4 features comprise 58.16% of total tree split decisions).*

### 4.2 Primary Architectural Cause 1: cAdvisor Rate Lookback & Warm-Up Ramp
In Prometheus, the CPU usage metric is computed using:
$$\text{rate}(\text{container\_cpu\_usage\_seconds\_total}[1\text{m}])$$
- At $t=0$, the workload transitions from idle ($0.5\text{m}$) to active load.
- Because the rate lookback window is **60 seconds**, the moving average takes 4 complete 15-second samples (60s) to fully reflect active load.
- In a 120-second active test (8 samples total), **the first 4 samples are mechanically ramping upward due to the rate window filter**:
  - `node-stable`: $16.4\text{m} \rightarrow 22.8\text{m} \rightarrow 34.2\text{m} \rightarrow 47.3\text{m} \rightarrow 25.2\text{m} \dots$
- Consequently, the linear fit across the 8-sample window exhibits a steep positive slope:
  - `node-stable` calculated `cpu_rel_slope` = **0.605**
- In the PHP-Apache training distribution:
  - `stable` mean `cpu_rel_slope` was **-0.028** (max was 0.422).
  - Only `increasing` had a positive mean `cpu_rel_slope` (**0.469**).
- Because `cpu_rel_slope` = 0.605 exceeds the training mean for `increasing`, the decision trees immediately route `node-stable` into `increasing` leaf nodes with **92.05% confidence**.

### 4.3 Primary Architectural Cause 2: Concurrency & Runtime Domain Shift
- **PHP-Apache (Training Domain):** Multi-process prefork architecture. Concurrent requests were distributed across multiple processes, amortizing burstiness. In training:
  - PHP-Apache `cpu_cv` mean was **0.132**; absolute maximum was **0.384**.
- **Node.js (Validation Domain):** Single-threaded event loop. Compute-intensive requests (`/cpu-work?duration=0.05`) block the event loop sequentially. Even modest user concurrency creates immediate request queueing, resulting in step-to-step variance:
  - `node-increasing`: `cpu_cv` = **0.711** and **0.567**
  - `node-periodic`: `cpu_cv` = **0.487**
  - `node-spike`: `cpu_cv` = **0.805** and **0.609**
  - `node-random-spike`: `cpu_cv` = **0.409**
- **Result:** **6 out of the 7 Node.js windows exhibited a `cpu_cv` strictly greater than the maximum `cpu_cv` ever seen in the entire PHP-Apache training dataset.**

### 4.4 Primary Architectural Cause 3: Incomplete Oscillation Capture in Periodic
- The periodic load generator operates on a 120-second cycle (sine wave).
- An 8-sample window captures $8 \times 15\text{s} = 120\text{s}$. However, due to warm-up latency, the recorded samples in `node-periodic` rose from $18.3\text{m}$ to $180.9\text{m}$ and decayed to $68.9\text{m}$.
- Rather than displaying multiple periodic cycles, the window contained a single broad crest. In the FFT spectral decomposition, `cpu_zero_crossings` = 2 and `cpu_lowfreq_power_frac` = 0.985. The trees interpreted this broad rise as a ramp rather than an oscillation, predicting `increasing` with **58.72% confidence**.

### 4.5 Primary Architectural Cause 4: Out-of-Bounds (OOB) Feature Violations
Comparing all 16 extracted features against the training min/max bounds reveals that **every single Node.js window lies substantially outside the training feature envelope**:

| Window ID | Group | True Pattern | Predicted | Number of OOB Features | Key Out-of-Bounds Features (Violating Training Envelope) |
|---|:---:|:---:|:---:|:---:|---|
| `node-stable_w1` | Canonical | `stable` | `increasing` | 1 / 16 | `cpu_diff_std_rel` ($0.401 > 0.389$) |
| `node-increasing_w1` | Canonical | `increasing` | `spike` | 6 / 16 | `cpu_rel_slope` ($2.15 > 1.04$), `cpu_cv` ($0.71 > 0.38$), `cpu_rel_range` ($2.09 > 1.19$), `cpu_half_logratio` ($1.38 > 0.71$), `cpu_peak_to_mean` ($2.11 > 1.59$), `cpu_trend_r2` ($0.978 > 0.958$) |
| `node-increasing_w2` | Canonical | `increasing` | `increasing` | 7 / 16 | `cpu_rel_slope` ($1.72 > 1.04$), `cpu_cv` ($0.57 > 0.38$), `cpu_rel_range` ($1.82 > 1.19$), `cpu_peak_to_mean` ($1.84 > 1.59$), `cpu_half_logratio` ($0.97 > 0.71$), `cpu_lag1_autocorr` ($0.979 > 0.969$), `cpu_trend_r2` ($0.983 > 0.958$) |
| `node-periodic_w1` | Canonical | `periodic` | `increasing` | 4 / 16 | `cpu_cv` ($0.49 > 0.38$), `cpu_rel_range` ($1.50 > 1.19$), `cpu_peak_to_mean` ($1.67 > 1.59$), `cpu_diff_std_rel` ($0.395 > 0.389$) |
| `node-random-spike_w1` | Quarantined | `random_spike` | `increasing` | 3 / 16 | `cpu_cv` ($0.41 > 0.38$), `cpu_rel_range` ($1.39 > 1.19$), `cpu_peak_to_mean` ($1.59 > 1.587$) |
| `node-spike_w1` | Quarantined | `spike` | `increasing` | 7 / 16 | `cpu_rel_slope` ($2.16 > 1.04$), `cpu_cv` ($0.81 > 0.38$), `cpu_rel_range` ($2.33 > 1.19$), `cpu_peak_to_mean` ($2.33 > 1.59$), `cpu_half_logratio` ($1.61 > 0.71$), `cpu_max_abs_diff_rel` ($1.16 > 0.80$), `cpu_diff_std_rel` ($0.55 > 0.39$) |
| `node-spike_w2` | Quarantined | `spike` | `increasing` | 7 / 16 | `cpu_rel_slope` ($1.46 > 1.04$), `cpu_cv` ($0.61 > 0.38$), `cpu_rel_range` ($1.81 > 1.19$), `cpu_peak_to_mean` ($1.96 > 1.59$), `cpu_half_logratio` ($1.20 > 0.71$), `cpu_max_abs_diff_rel` ($0.97 > 0.80$), `cpu_diff_std_rel` ($0.46 > 0.39$) |

---

## 5. Assessment of OOD Confidence Thresholding & Abstention

A central question in out-of-distribution evaluation is whether low prediction confidence can be used as an automated filter or abstention mechanism.

### 5.1 Empirical Failure of Probability-Based Confidence Thresholding
When examining the model's output probabilities ($\max_k P(y=k)$):
- **Misclassified Windows:**
  - `node-stable`: Confidence = **92.05%** (predicted `increasing`)
  - `node-spike_w1`: Confidence = **88.50%** (predicted `increasing`)
  - `node-spike_w2`: Confidence = **87.50%** (predicted `increasing`)
  - `node-random-spike`: Confidence = **80.77%** (predicted `increasing`)
- **Correct Window:**
  - `node-increasing_w2`: Confidence = **51.28%** (predicted `increasing`)

#### Consequence
If an operator applies an intuitive confidence threshold $\tau$ (such as $\tau = 0.70$ or $\tau = 0.60$):
1. **The single correct prediction (`node-increasing_w2`, conf 51.3%) would be rejected / abstained.**
2. **The severely misclassified windows (`node-stable`, `node-spike`, `node-random_spike`) would all be accepted with false certainty (>80% confidence).**

### 5.2 Mathematical Root Cause
Random Forest classifiers produce probabilities based on the proportion of training samples in the terminal leaf node reached by an input vector:
$$P(y = c \mid \mathbf{x}) = \frac{1}{T} \sum_{t=1}^T \frac{N_{t, c}}{N_t}$$
Decision trees partition feature space using axis-aligned orthogonal splits that extend infinitely beyond the training data bounds:
$$\text{If } x_i > \theta_i \implies \text{Route Right}$$
When an extreme out-of-distribution point ($\text{cpu\_rel\_slope} = 2.15$, well beyond $\theta_{\max} = 1.04$) enters the tree, it traverses directly to the outermost leaf node. Because that extreme leaf node contained 90%+ `increasing` samples during training, the forest assigns a 92% probability vote to `increasing`.

**Finding:** The Random Forest's output probability is an index of leaf purity, **not a measure of feature-space density or data familiarity**. It is fundamentally incapable of self-detecting domain shift.

### 5.3 Valid OOD Detection Alternative: Feature Envelope & Distance Gates
The empirical evidence demonstrates that while output probabilities fail, **feature-space bounding box checks succeed 100% of the time**:
- Every single misclassified window violated between 1 and 7 feature bounds of the training domain.
- An abstention gate based on feature bounding boxes (e.g., *“abstain if any feature exceeds $[\min_{\text{train}}, \max_{\text{train}}]$”*) would correctly flag 100% of the OOD windows without relying on corrupt probability estimates.

---

## 6. Whether Existing Data Supports Further Evaluation

| Evaluation Type | Is Existing Data Sufficient? | Empirical Ground Truth & Constraints |
|---|:---:|---|
| **Definitive Classification Accuracy** | **NO** | With only 4 canonical windows (and 3 quarantined windows), sample size is statistically underpowered. It serves only as diagnostic proof of domain shift, not a measurable accuracy benchmark. |
| **Model Retraining or Calibration** | **NO** | Research constraints strictly prohibit retraining on Node.js data or combining PHP and Node.js datasets. |
| **OOD Feature-Space Detection** | **YES** | The 7 windows provide clear, unambiguous data to evaluate feature-envelope bounding boxes, Mahalanobis distances, or Isolation Forests against the training envelope. |
| **60s CPU Forward Forecasting** | **YES (with adaptation)** | The 5 runs contain clean 15-second CPU series. However, `forecast_workload.py` cannot run out-of-the-box because its default constraint ($\text{MIN\_TRAIN}=12, \text{HORIZON}=4 \implies 16\text{ points}$) skips 8-sample traces. Backtesting requires setting $\text{MIN\_TRAIN} \le 5$. |
| **Right-Sizing Safety Evaluation** | **YES** | The conservative percentile right-sizing engine in `live_pipeline.py` can be evaluated directly on the 5 traces against the 100m/200m container baseline. |

---

## 7. Recommendation for the Next Smallest Necessary Step

Based strictly on the evidence gathered in this diagnostic:

### Recommended Next Step
**Do not attempt to tune or retrain the classifier for Node.js.** Doing so violates research constraints and compromises the role of Node.js as an independent out-of-distribution validation test.

Instead, execute the smallest necessary evaluation step:
1. **Implement an Explicit Feature-Envelope OOD Gate in the Evaluation Pipeline:**
   Before invoking the classifier, compare input window features against the PHP-Apache training feature boundaries (`train_min`, `train_max`). If any core feature (such as `cpu_cv` or `cpu_rel_slope`) falls outside the training envelope, the pipeline should output:
   $$\text{status: "out\_of\_distribution\_abstain"}, \quad \text{predicted\_pattern: "unvalidated\_workload"}$$
2. **Evaluate the Downstream Safety of the Right-Sizing Engine under Misclassification:**
   Since classification collapses to `increasing` (or abstains), determine whether K8sight's downstream right-sizing engine remains safe. Specifically, verify whether right-sizing recommendations generated from the `increasing` forecaster (`drift`) or fallback percentiles still protect the Node.js container from CPU starvation and CFS throttling under the 100m/200m baseline.

---

## Files Inspected & Read-Only Safety Confirmation

### Inspected Project Files
- `workloads/node-app/node-app.yaml`
- `workloads/node-app/server.js`
- `monitoring/prometheus/prometheus.yml`
- `monitoring/prometheus/deployment.yaml`
- `monitoring/prometheus/rbac.yaml`
- `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/split_mapping.json`
- `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv`
- `dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01/manifest.json`
- `dataset_schema_v1/validated_runs_phase26/node-stable-low-r1-2026111401-context-validated-01/observations.csv`
- `dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01/manifest.json`
- `dataset_schema_v1/validated_runs_phase26/node-increasing-low-r1-20261114-context-validated-01/observations.csv`
- `dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01/manifest.json`
- `dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115-context-validated-01/observations.csv`
- `dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01/manifest.json`
- `dataset_schema_v1/validated_runs_phase26/node-random-spike-safety8u-r1-20261115-context-validated-01/observations.csv`
- `dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01/manifest.json`
- `dataset_schema_v1/validated_runs_phase26/node-spike-safety8u-r1-20261115-context-validated-01/observations.csv`
- `classifier_output_v2/workload_classifier.joblib`
- `classifier_output_v2/feature_importances.csv`
- `classifier_output_v2/metrics.json`
- `classifier_eval_phase26_node/README.md`
- `classifier_eval_phase26_node/metrics.json`
- `classifier_eval_phase26_node/predictions.csv`
- `classifier_eval_phase26_node/confusion_matrix.csv`
- `classifier_eval_phase26_node/classification_report.txt`
- `train_workload_classifier.py`
- `forecasting_models.py`
- `forecast_workload.py`
- `right_sizing_engine.py`
- `compare_right_sizing_baselines.py`
- `ui/backend/config.py`
- `ui/backend/main.py`
- `ui/backend/live_pipeline.py`
- `ui/backend/comparison_pipeline.py`
- `ui/frontend/src/context/WorkloadContext.jsx`
- `ui/frontend/src/pages/WorkloadsPage.jsx`
- `ui/frontend/src/pages/WorkloadIntelligencePage.jsx`
- `nodejs_validation_completion/gap_analysis.md`

### Safety Confirmation
- **Source Code:** No modifications made to any repository source file.
- **Datasets & Models:** No datasets altered, combined, or retrained.
- **Kubernetes & Docker:** No cluster modifications, deployments, or traffic generated.
- **Runtime:** Strictly read-only inspection.
