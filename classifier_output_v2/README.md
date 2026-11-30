# K8sight Workload Classifier V2

## Overview

This directory contains the trained artifacts, evaluation metrics, and cross-validation search results for the **K8sight Workload Classifier V2**, developed as part of the controlled Day 2 Classifier Improvement Phase.

The classifier is designed to identify five workload patterns on Kubernetes pods from multi-metric feature windows (CPU and memory telemetry):
- `stable`
- `increasing`
- `periodic`
- `spike`
- `random_spike`

---

## Dataset & Partitioning Summary

The model was developed exclusively on the expanded `k8sight_cpu_memory_v2` dataset:
- **Total Validated Runs**: 37 runs (15 baseline V1 runs + 22 Day 7 expansion runs).
- **Total Observations**: 1,526 raw observations.
- **Total Feature Windows**: 348 windows (8-sample sliding window, 15-second collection step, stride 1).
- **Split Scheme**: Run-level stratified split (zero run overlap between train and test).
  - **Training Partition**: 255 windows across 27 runs (used strictly for model selection and cross-validation).
  - **Locked Test Partition**: 93 windows across 10 runs (evaluated **exactly once** for the winning model).

---

## Controlled Model Search & Selection

A rigorous 5-fold `StratifiedGroupKFold` cross-validation was conducted exclusively on the 255 training windows, grouping by `run_id` to enforce complete run separation across folds.

### Candidate Model Families Evaluated (128 configurations):
1. **Reference Baseline**: V1 Logistic Regression architecture (`StandardScaler` + `LogisticRegression(class_weight="balanced")`) evaluated on V2 training partition.
2. **Regularized Logistic Regression**:
   - L2 regularization ($C \in [0.05, 0.1, 0.5, 1.0, 2.0, 5.0]$) across full 16 features and pruned 15 features (dropping collinear `cpu_hf_power_frac`).
   - ElasticNet regularization ($C \in [0.1, 0.5, 1.0]$, $l_1 \in [0.3, 0.5, 0.7]$) using SAGA solver.
3. **Random Forest Ensembles**:
   - $n_{\text{estimators}} \in [200, 400]$
   - $\text{max\_depth} \in [3, 5, 7, \text{None}]$
   - $\text{min\_samples\_leaf} \in [1, 2, 4]$
   - Balanced class weighting.
4. **Extra Trees Ensembles**:
   - $n_{\text{estimators}} \in [200, 400]$, $\text{max\_depth} \in [3, 5, 7, \text{None}]$, $\text{min\_samples\_leaf} \in [1, 2, 4]$.

### Model Selection Criterion:
Candidate selection was strictly governed by Out-Of-Fold (OOF) **Macro-F1** across all 5 cross-validation folds.

### Winning Candidate:
- **Model**: `RandomForest_n400_d7_leaf1_all_16`
- **Architecture**: `RandomForestClassifier(n_estimators=400, max_depth=7, min_samples_leaf=1, class_weight='balanced', random_state=42)`
- **Feature Set**: Full 16 features (see below).
- **Training Cross-Validation Performance**:
  - Out-of-Fold Macro-F1: **0.6602**
  - Out-of-Fold Balanced Accuracy: **66.26%**
  - Out-of-Fold Overall Accuracy: **67.45%**

---

## Locked Final Test Evaluation (N = 93 Windows, 10 Runs)

The selected winning model was fit once on all 255 training windows and evaluated **exactly once** on the locked 93-window test set.

### Core Test Metrics:
| Metric | Classifier V1 (Evaluated on V2 Test Set) | Classifier V2 (Winning Model) | Absolute Delta | Relative Gain |
| :--- | :--- | :--- | :--- | :--- |
| **Accuracy** | 66.67% (62/93) | **73.12%** (68/93) | **+6.45%** | +9.68% |
| **Balanced Accuracy** | 67.08% | **72.81%** | **+5.73%** | +8.54% |
| **Macro-F1 Score** | 0.6775 | **0.7317** | **+0.0542** | +8.00% |
| **Weighted-F1 Score** | 0.6784 | **0.7339** | **+0.0555** | +8.18% |

### Sub-Partition Breakdown:
- **Day 7 Unseen Test Runs** (45 windows, 5 runs):
  - V1 Accuracy: 57.78%
  - **V2 Accuracy: 77.78% (+20.00% improvement!)**
  - V2 Macro-F1: 0.7682
- **V1 Held-Out Test Runs** (48 windows, 5 runs):
  - V1 Accuracy: 75.00%
  - **V2 Accuracy: 68.75%**
  - V2 Macro-F1: 0.6460

### Per-Class Test Performance (V2):
| Workload Class | Precision | Recall | F1-Score | Support (Windows) | Primary Improvement Over V1 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **spike** | **1.0000** | **0.9474** | **0.9730** | 19 | Flawless spike isolation; zero false positives. |
| **periodic** | **0.8333** | **0.7895** | **0.8108** | 19 | Harmonic power captures cyclic oscillations cleanly. |
| **stable** | **0.5385** | **0.7368** | **0.6222** | 19 | **Massive leap from V1's 30.0% recall** (+43.7% gain). |
| **increasing** | **0.6000** | **0.6667** | **0.6316** | 18 | Strong memory slope and CPU slope alignment. |
| **random_spike** | **0.8182** | **0.5000** | **0.6207** | 18 | Eliminated the massive false attractor effect of V1. |

### Confusion Matrix (Rows = Ground Truth, Columns = Predicted):
```
                 stable  increasing  periodic  spike  random_spike
stable             14         5          0       0             0
increasing          6        12          0       0             0
periodic            0         3         15       0             1
spike               0         0          0      18             1
random_spike        6         0          3       0             9
```

---

## Feature Importances

Calculated via Gini impurity reduction across all 400 decision trees:
1. `mem_rel_range`: **31.45%** (primary discriminator between dynamic and static loads)
2. `mem_rel_slope`: **11.84%** (separates cumulative ramping from cyclic oscillations)
3. `cpu_rel_slope`: **7.70%** (short-term CPU trajectory)
4. `mem_cpu_corr`: **7.17%** (concurrency correlation)
5. `cpu_cv`: **5.82%** (coefficient of variation)
6. `cpu_half_logratio`: **5.28%** (bipartite window slope comparison)
7. `cpu_rel_range`: **4.87%** (normalized CPU dynamic range)
8. `cpu_max_abs_diff_rel`: **4.46%** (step-change magnitude)
9. `cpu_peak_to_mean`: **4.05%** (burst prominence)
10. `cpu_diff_std_rel`: **3.50%** (telemetry jitter / volatility)
11. `cpu_lowfreq_power_frac`: **3.05%** (dominant cyclic power fraction)
12. `cpu_hf_power_frac`: **3.05%** (high-frequency noise fraction)
13. `cpu_skew`: **2.79%** (distribution asymmetry)
14. `cpu_lag1_autocorr`: **2.21%** (temporal persistence)
15. `cpu_trend_r2`: **1.79%** (linear fit goodness)
16. `cpu_zero_crossings`: **0.98%** (oscillatory frequency count)

---

## Artifact Inventory

- `workload_classifier.joblib`: Complete trained model bundle containing the fitted `RandomForestClassifier` and production configuration metadata.
- `cv_summary.csv`: Full performance table for all 128 tested configurations across 5 folds.
- `oof_predictions.csv`: Out-of-fold predictions and class probabilities for all 255 training windows.
- `test_metrics.json`: Machine-readable final test evaluation metrics, class reports, and confusion matrix.
- `test_classification_report.txt`: Human-readable classification report on the 93 test windows.
- `test_confusion_matrix.csv`: Confusion matrix values in CSV format.
- `test_confusion_matrix.png`: Heatmap visualization of the test confusion matrix.
- `cv_confusion_matrix.png`: Heatmap visualization of the cross-validation confusion matrix.
- `per_run_metrics.csv`: Window counts, correct counts, and accuracy broken down by individual test run.
- `feature_importances.csv`: Ranked feature importance weights for all 16 features.
- `experiment_manifest.json`: Execution metadata, timestamps, seed, and data provenance.

