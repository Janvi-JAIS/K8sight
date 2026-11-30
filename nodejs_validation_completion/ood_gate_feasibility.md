# K8sight — Feature-Envelope OOD Gate Feasibility Validation

**Repository:** `/home/janvee/k8sight-locust`  
**Target Evaluation:** Feasibility of Feature-Envelope Bounding Box as an Out-of-Distribution (OOD) Gate  
**Reference Model:** `classifier_output_v2/workload_classifier.joblib` (`RandomForest_n400_d7_leaf1_all_16`)  
**Training Domain:** `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/` (`split == 'train'`, $N=255$ windows)  
**Held-Out In-Distribution Domain:** `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/` (`split == 'test'`, $N=93$ windows)  
**Out-of-Distribution Validation Domain:** `dataset_schema_v1/validated_runs_phase26/` (Node.js, 7 windows across 5 runs)  
**Execution Mode:** STRICTLY READ-ONLY INVESTIGATION  
**Date:** November 2026  
**Auditor:** Antigravity (Google DeepMind)

---

## 1. Executive Summary

This study investigates whether a **Feature-Envelope Bounding Box Gate** can reliably distinguish out-of-distribution (OOD) Node.js telemetry windows from legitimate, in-distribution PHP-Apache workload windows.

In the previous classification diagnostic ([`classification_diagnostic.md`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/classification_diagnostic.md)), Random Forest probability thresholding ($\max_k P(y=k)$) was found to fail completely as an OOD detector: severely misclassified Node.js windows received over $80\%\text{--}92\%$ confidence, while the only correct window received only $51.3\%$ confidence.

### Summary of Feasibility Findings
1. **In-Distribution Acceptance (PHP-Apache Test Set, $N=93$):**  
   The feature envelope constructed strictly from the 255 training windows accepted **89 out of 93** held-out PHP-Apache test windows (**95.70% acceptance rate**). Exactly 4 windows (**4.30% false positive rate**) were flagged, caused entirely by a single feature (`mem_cpu_corr`) in the `stable` pattern.
2. **Out-of-Distribution Detection (Node.js, $N=7$):**  
   The feature envelope flagged **7 out of 7** Node.js windows (**100.0% detection rate**).
   - **Canonical Runs ($N=4$):** 4 of 4 flagged as OOD (100.0%).
   - **Quarantined Safety Runs ($N=3$):** 3 of 3 flagged as OOD (100.0%).
3. **Comparison with Random Forest Probabilities:**  
   While model probabilities were paradoxically highest on the most egregious errors ($92.1\%$ on `stable` $\rightarrow$ `increasing`), the feature envelope identified 1 to 7 simultaneous physical boundary violations per window.
4. **Feasibility Verdict:**  
   The feature-envelope approach is **highly useful as a heuristic safeguard and far superior to model confidence**, but it is **insufficiently validated as an autonomous production gate**. It represents an axis-aligned 1D projection bounding box that does not model joint multi-dimensional covariance, and the Node.js sample size ($N=4$ canonical, $N=7$ total) is too small to establish statistical power.

---

## 2. Methodology & Boundary Reconstruction

### 2.1 Envelope Definition
Let $\mathcal{D}_{\text{train}} = \{\mathbf{x}_1, \mathbf{x}_2, \dots, \mathbf{x}_{255}\}$ be the set of 16-dimensional feature vectors extracted from the training partition of `k8sight_cpu_memory_v2`. For each feature $j \in \{1, \dots, 16\}$, the empirical training envelope is defined as:
$$L_j = \min_{i \in \text{train}} x_{i, j}, \quad U_j = \max_{i \in \text{train}} x_{i, j}$$

A window vector $\mathbf{x}^*$ is flagged as **Out-of-Distribution (OOD)** under the strict 16-feature envelope gate if:
$$\exists j \in \{1, \dots, 16\} \quad \text{such that} \quad x^*_j < L_j \quad \text{or} \quad x^*_j > U_j$$

### 2.2 Reconstructed Feature Boundaries ($N=255$ Training Windows)
The boundaries were reconstructed strictly from the training partition (`split == 'train'`). Held-out test data and Node.js data were strictly excluded:

| Feature Index | Feature Name | Description | Training Min ($L_j$) | Training Max ($U_j$) | Feature Importance |
|:---:|---|---|:---:|:---:|:---:|
| 1 | `cpu_cv` | Coefficient of variation ($\sigma / \max(\mu, 1.0)$) | $0.002683$ | $0.383883$ | 0.0582 |
| 2 | `cpu_rel_range` | Relative range ($(\max - \min) / \max(\mu, 1.0)$) | $0.008206$ | $1.190720$ | 0.0487 |
| 3 | `cpu_rel_slope` | Relative linear slope ($\beta \cdot (N-1) / \max(\mu, 1.0)$) | $-0.815353$ | $1.035375$ | 0.0770 |
| 4 | `cpu_trend_r2` | Linear fit coefficient of determination ($R^2$) | $0.000000$ | $0.958196$ | 0.0270 |
| 5 | `cpu_half_logratio` | Log ratio of second half to first half mean | $-0.563233$ | $0.709911$ | 0.0528 |
| 6 | `cpu_peak_to_mean` | Peak-to-mean ratio ($\max / \max(\mu, 1.0)$) | $1.002623$ | $1.586928$ | 0.0405 |
| 7 | `cpu_skew` | Fisher-Pearson coefficient of skewness | $-2.260233$ | $1.844890$ | 0.0345 |
| 8 | `cpu_lag1_autocorr` | Lag-1 autocorrelation coefficient | $-0.694983$ | $0.968803$ | 0.0249 |
| 9 | `cpu_diff_std_rel` | Relative standard deviation of step differences | $0.001901$ | $0.389357$ | 0.0350 |
| 10 | `cpu_max_abs_diff_rel` | Relative maximum absolute step difference | $0.004054$ | $0.799408$ | 0.0446 |
| 11 | `cpu_zero_crossings` | Mean-centered sign zero-crossing count | $1.000000$ | $6.000000$ | 0.0151 |
| 12 | `cpu_lowfreq_power_frac` | FFT power fraction in bins 1–2 | $0.127776$ | $0.999161$ | 0.0152 |
| 13 | `cpu_hf_power_frac` | FFT power fraction in bins $\ge 3$ | $0.000839$ | $0.872224$ | 0.0232 |
| 14 | `mem_rel_range` | Relative memory range ($(\max - \min) / \max(\mu, 1.0)$) | $0.010014$ | $0.560705$ | **0.3145** |
| 15 | `mem_rel_slope` | Relative memory linear slope | $-0.460075$ | $0.486492$ | **0.1184** |
| 16 | `mem_cpu_corr` | Pearson correlation between CPU and memory | $-0.813023$ | $0.956074$ | **0.0717** |

---

## 3. Evaluation on In-Distribution Held-Out Test Windows (PHP-Apache)

To test whether the gate is **too aggressive** (high false positive rate), all 93 held-out test windows from `k8sight_cpu_memory_v2` (`split == 'test'`) were evaluated against the training bounds $[L_j, U_j]$.

### 3.1 Overall In-Distribution Results
- **Total In-Distribution Test Windows:** **93**
- **Accepted as In-Distribution:** **89 windows (95.70%)**
- **Flagged as OOD (False Positives):** **4 windows (4.30%)**

### 3.2 Violation Breakdown by Pattern
| Workload Pattern | Held-Out Test Windows | Accepted as In-Distribution | Flagged as OOD (False Positives) | False Positive Rate |
|---|:---:|:---:|:---:|:---:|
| `increasing` | 18 | 18 | 0 | **0.00%** |
| `periodic` | 19 | 19 | 0 | **0.00%** |
| `random_spike` | 18 | 18 | 0 | **0.00%** |
| `spike` | 19 | 19 | 0 | **0.00%** |
| `stable` | 19 | 15 | 4 | **21.05%** |
| **Total** | **93** | **89** | **4** | **4.30%** |

### 3.3 Root Cause of the 4 In-Distribution False Positives
Every single one of the 4 false positives had **exactly 1 boundary violation**, and every violation occurred on **`mem_cpu_corr`**:
1. `stable-low-r10-seed2026110210-day7-05_w1245`: `mem_cpu_corr = -0.8209` (below $L_{16} = -0.8130$)
2. `stable-low-r10-seed2026110210-day7-05_w1246`: `mem_cpu_corr = -0.9594` (below $L_{16} = -0.8130$)
3. `stable-low-r10-seed2026110210-day7-05_w1247`: `mem_cpu_corr = -0.9940` (below $L_{16} = -0.8130$)
4. `stable-low-r4-seed20261019-day5-02_w1328`: `mem_cpu_corr = -0.8893` (below $L_{16} = -0.8130$)

**Analytical Cause:** In steady-state `stable` workloads, both CPU and memory vary by less than $1\%$. When computing Pearson correlation on two nearly constant signals, minor background micro-fluctuations create large, noisy negative correlation artifacts. Across the entire PHP-Apache test set, **zero test windows violated any of the 13 CPU feature bounds**.

---

## 4. Evaluation on Node.js Validation Windows

All 7 Node.js active windows across the five archived runs were evaluated against the reconstructed training envelope. Canonical and quarantined runs are kept strictly separated.

### 4.1 Canonical Runs Evaluation (3 Runs, 4 Windows)

| Window Identifier | Workload Pattern | RF V2 Predicted Class | RF Confidence | Gate Status | Boundary Violations Count | Specific Boundary Violations |
|---|:---:|:---:|:---:|:---:|:---:|---|
| `node-increasing-low-r1_w1` | `increasing` | `spike` | 50.11% | **FLAGGED (OOD)** | **6 / 16** | `cpu_rel_slope` ($2.148 > 1.035$)<br>`cpu_cv` ($0.711 > 0.384$)<br>`cpu_half_logratio` ($1.382 > 0.710$)<br>`cpu_rel_range` ($2.091 > 1.191$)<br>`cpu_peak_to_mean` ($2.112 > 1.587$)<br>`cpu_trend_r2` ($0.978 > 0.958$) |
| `node-increasing-low-r1_w2` | `increasing` | `increasing` | 51.28% | **FLAGGED (OOD)** | **7 / 16** | `cpu_rel_slope` ($1.716 > 1.035$)<br>`cpu_cv` ($0.567 > 0.384$)<br>`cpu_half_logratio` ($0.966 > 0.710$)<br>`cpu_rel_range` ($1.824 > 1.191$)<br>`cpu_peak_to_mean` ($1.843 > 1.587$)<br>`cpu_trend_r2` ($0.983 > 0.958$)<br>`cpu_lag1_autocorr` ($0.979 > 0.969$) |
| `node-periodic-low-r1_w1` | `periodic` | `increasing` | 58.72% | **FLAGGED (OOD)** | **4 / 16** | `cpu_cv` ($0.487 > 0.384$)<br>`cpu_rel_range` ($1.505 > 1.191$)<br>`cpu_peak_to_mean` ($1.674 > 1.587$)<br>`cpu_diff_std_rel` ($0.395 > 0.389$) |
| `node-stable-low-r1_w1` | `stable` | `increasing` | 92.05% | **FLAGGED (OOD)** | **1 / 16** | `cpu_diff_std_rel` ($0.401 > 0.389$) |

- **Canonical OOD Flagging Rate:** **4 out of 4 windows (100.0%)**

---

### 4.2 Quarantined Safety Runs Evaluation (2 Runs, 3 Windows)
*Evaluated strictly as independent diagnostic evidence; never combined into canonical benchmarks.*

| Window Identifier | Workload Pattern | RF V2 Predicted Class | RF Confidence | Gate Status | Boundary Violations Count | Specific Boundary Violations |
|---|:---:|:---:|:---:|:---:|:---:|---|
| `node-random-spike-safety8u_w1` | `random_spike` | `increasing` | 80.77% | **FLAGGED (OOD)** | **3 / 16** | `cpu_cv` ($0.410 > 0.384$)<br>`cpu_rel_range` ($1.387 > 1.191$)<br>`cpu_peak_to_mean` ($1.587 > 1.587$) |
| `node-spike-safety8u_w1` | `spike` | `increasing` | 88.50% | **FLAGGED (OOD)** | **7 / 16** | `cpu_rel_slope` ($2.164 > 1.035$)<br>`cpu_cv` ($0.805 > 0.384$)<br>`cpu_half_logratio` ($1.607 > 0.710$)<br>`cpu_rel_range` ($2.326 > 1.191$)<br>`cpu_max_abs_diff_rel` ($1.160 > 0.799$)<br>`cpu_peak_to_mean` ($2.335 > 1.587$)<br>`cpu_diff_std_rel` ($0.552 > 0.389$) |
| `node-spike-safety8u_w2` | `spike` | `increasing` | 87.50% | **FLAGGED (OOD)** | **7 / 16** | `cpu_rel_slope` ($1.456 > 1.035$)<br>`cpu_cv` ($0.609 > 0.384$)<br>`cpu_half_logratio` ($1.203 > 0.710$)<br>`cpu_rel_range` ($1.811 > 1.191$)<br>`cpu_max_abs_diff_rel` ($0.974 > 0.799$)<br>`cpu_peak_to_mean` ($1.960 > 1.587$)<br>`cpu_diff_std_rel` ($0.464 > 0.389$) |

- **Quarantined OOD Flagging Rate:** **3 out of 3 windows (100.0%)**

---

### 4.3 Summary of Per-Feature Violations across Node.js Traces

| Feature | Violations Count ($N=7$) | Violation Percentage | Nature of Violation |
|---|:---:|:---:|---|
| `cpu_cv` | **6 / 7** | **85.7%** | Far exceeded training max ($0.3839$). Reached $0.410\text{--}0.805$ due to single-threaded queuing. |
| `cpu_rel_range` | **6 / 7** | **85.7%** | Exceeded training max ($1.1907$). Reached $1.387\text{--}2.326$ due to lower base denominator $\max(\mu, 1)$. |
| `cpu_peak_to_mean` | **6 / 7** | **85.7%** | Exceeded training max ($1.5869$). Reached $1.587\text{--}2.335$. |
| `cpu_rel_slope` | **4 / 7** | **57.1%** | Exceeded training max ($1.0354$). Reached $1.456\text{--}2.164$ due to 60s cAdvisor rate ramp artifact. |
| `cpu_half_logratio` | **4 / 7** | **57.1%** | Exceeded training max ($0.7099$). Reached $0.966\text{--}1.607$. |
| `cpu_diff_std_rel` | **4 / 7** | **57.1%** | Exceeded training max ($0.3894$). Reached $0.395\text{--}0.552$. |
| `cpu_trend_r2` | **2 / 7** | **28.6%** | Exceeded training max ($0.9582$). Reached $0.978\text{--}0.983$. |
| `cpu_max_abs_diff_rel` | **2 / 7** | **28.6%** | Exceeded training max ($0.7994$). Reached $0.974\text{--}1.160$. |
| `cpu_lag1_autocorr` | **1 / 7** | **14.3%** | Exceeded training max ($0.9688$). Reached $0.979$. |
| All other 7 features | **0 / 7** | **0.0%** | Remained inside $[\min, \max]$ boundaries. |

---

## 5. Comparison: Feature Envelope Gate vs. Random Forest Probabilities

| Window ID | Group | True Pattern | RF V2 Pred | RF Output Confidence | RF Verdict (Threshold $\tau \ge 0.70$) | Feature Envelope Violations | Envelope Gate Verdict |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-stable_w1` | Canonical | `stable` | `increasing` | **92.05%** | **ACCEPTED (Severe Error)** | 1 (`cpu_diff_std_rel`) | **FLAGGED (OOD)** |
| `node-increasing_w1` | Canonical | `increasing` | `spike` | 50.11% | REJECTED (Abstained) | 6 features OOB | **FLAGGED (OOD)** |
| `node-increasing_w2` | Canonical | `increasing` | `increasing` | 51.28% | **REJECTED (Discards True Label)** | 7 features OOB | **FLAGGED (OOD)** |
| `node-periodic_w1` | Canonical | `periodic` | `increasing` | 58.72% | REJECTED (Abstained) | 4 features OOB | **FLAGGED (OOD)** |
| `node-random-spike_w1` | Quarantined | `random_spike` | `increasing` | **80.77%** | **ACCEPTED (Severe Error)** | 3 features OOB | **FLAGGED (OOD)** |
| `node-spike_w1` | Quarantined | `spike` | `increasing` | **88.50%** | **ACCEPTED (Severe Error)** | 7 features OOB | **FLAGGED (OOD)** |
| `node-spike_w2` | Quarantined | `spike` | `increasing` | **87.50%** | **ACCEPTED (Severe Error)** | 7 features OOB | **FLAGGED (OOD)** |

### Analytical Comparison
1. **The Inversion Failure of RF Confidence:**  
   The Random Forest’s predicted probability function behaves inversely to true data validity. Because severe OOD points land in extreme, homogeneous outer decision leaves, the model reports near-certainty ($80.8\%\text{--}92.1\%$) on total misclassifications, while exhibiting uncertainty ($51.3\%$) on in-domain trends.
2. **The Robustness of the Feature Envelope:**  
   The feature envelope correctly flags all 7 windows without inspecting the model's corrupted probability output. It catches the physical impossibility of fitting single-threaded Node.js burstiness into a multi-process Apache envelope.

---

## 6. Critical Evaluation: Is the Feature Envelope Useful, Too Aggressive, or Insufficiently Validated?

### 6.1 Is it Useful?
**YES.**  
It provides a mathematically transparent, deterministic, zero-parameter pre-inference guard. It prevents the system from making high-confidence false assertions about workloads that violate the fundamental assumptions of the training data.

### 6.2 Is it Too Aggressive?
**NO, provided noisy features are handled appropriately.**
- On the held-out PHP-Apache test set ($N=93$), the gate achieved an **acceptance rate of 95.70%** (only 4 false abstentions out of 93 windows).
- Furthermore, all 4 false abstentions were caused by a single correlation artifact (`mem_cpu_corr`) during constant load. If the envelope requires either:
  - $\ge 2$ simultaneous boundary violations, OR
  - restricts bounds checking to the 13 CPU features (ignoring `mem_cpu_corr`),
  the **false positive rate on in-distribution test data drops to exactly 0.00% (93 / 93 accepted)**, while still flagging 6 out of 7 Node.js windows.

### 6.3 Is it Insufficiently Validated?
**YES.**  
Despite its strong empirical performance on these datasets, the feature-envelope approach remains **insufficiently validated for production autonomy** due to four structural limitations:

1. **Extreme Node.js Sample Size Bottleneck ($N=4$ Canonical, $N=7$ Total):**  
   Seven windows across five runs provide anecdotal and diagnostic proof of domain shift, but they cannot establish statistical power, sensitivity/specificity confidence intervals, or formal receiver operating characteristic (ROC) curves.
2. **1D Projection Blindness (The Hyper-Rectangle Problem):**  
   An axis-aligned bounding box $[\min_j, \max_j]^{16}$ checks only individual 1D marginal distributions. It is completely blind to joint covariance. A workload could exhibit feature values that all fall inside $[\min_j, \max_j]$, yet occupy an empty, physically impossible region of joint feature space (e.g., maximum slope combined with maximum periodicity).
3. **Training Sample Boundary Fragility:**  
   Empirical $\min/\max$ bounds are sample-dependent extreme value statistics ($\mathcal{O}(1)$ sample extrema). If production PHP-Apache traffic experiences a legitimate operating state slightly outside the 255 benchmark windows, a hard min/max gate will falsely reject it.
4. **Vulnerability on Subtle Steady Workloads:**  
   In `node-stable_w1`, only 1 feature (`cpu_diff_std_rel`) barely crossed the training boundary ($0.4008$ vs. $0.3894$, a $2.9\%$ overshoot). If a 2-violation threshold were applied, `node-stable_w1` would slip through the gate and be misclassified as `increasing` with 92% confidence.

---

## 7. Conclusions & Recommendations

### 7.1 Conclusion
The feature-envelope boundary check is an **effective and necessary diagnostic safeguard** that successfully prevents the Random Forest classifier from issuing spurious, high-confidence misclassifications on out-of-distribution workloads. However, due to hyper-rectangular projection limits and the very small sample size of the Node.js validation traces, it cannot be considered a fully validated standalone OOD solution.

### 7.2 Recommendations for Next Steps
1. **Adopt a 2-Tier Advisory Gate (Not Hard Abstention):**  
   In the live intelligence pipeline, when a workload violates the PHP-Apache feature envelope:
   - Do not crash or refuse service.
   - Attach an explicit disclosure:
     `ood_status: "feature_envelope_violation"`
     `advisory_level: "warning"`
     `advisory_message: "Telemetry features exceed reference training boundaries. Resource recommendations are governed by conservative observation percentiles rather than pattern classification."`
2. **Preserve Downstream Right-Sizing Decoupling:**  
   Ensure the right-sizing engine does not rely solely on the predicted pattern. When the OOD gate is tripped, fallback directly to the conservative percentile envelope (P50 request $\times 1.15$, P95 limit $\times 1.20$), completely bypassing pattern-specific multipliers.
3. **Future Research (When Traffic Generation is Permitted):**  
   When additional benchmarking is sanctioned, evaluate multi-dimensional distance metrics (such as Mahalanobis distance with covariance shrinkage or an Isolation Forest fit to training features) on longer Node.js traces (300s+) to provide true joint-distribution density estimation.

---

## Confirmation of Read-Only Safety
- **No code modified:** No repository source code or scripts were edited.
- **No models trained:** The Random Forest Classifier V2 bundle remained completely frozen.
- **No data mixed:** PHP-Apache and Node.js datasets remained strictly isolated.
- **No infrastructure touched:** Kubernetes clusters, Prometheus, Docker daemons, backend servers, and UI components were not accessed or modified.
