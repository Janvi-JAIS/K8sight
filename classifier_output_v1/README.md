# K8sight workload-pattern classifier (Stratified Run-Level Split)

This classifier trains and evaluates across 15 accepted Day 4–5 runs using
a stratified run-level train/test partition.

## Method
- Input: `/home/janvee/k8sight-locust/dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/feature_windows.csv`, 142 total feature windows.
- Classes: stable, increasing, periodic, spike, random_spike.
- Window: 8 samples = 120 seconds; stride=1.
- Partitioning: Stratified run-level split (10 train runs, 5 test runs).
- Features: 16 CPU/memory features only. All run/window IDs, timestamps, and summary statistics are excluded.
- Candidate models: logistic regression and random forest; stratified dummy reference.
- Selection: higher test macro-F1; differences below 0.02 favour logistic regression.
- Selected model: **logistic_regression**.

## Important Methodological Limitations
- **Test partition size**: exactly one run per workload class is held out in the test partition (5 test runs total, 48 feature windows).
- **Limited stable cohort**: the `stable` workload class contains only 2 accepted runs in total across the entire cohort (1 train run with 9 windows, 1 test run with 10 windows).
- **Cluster & environment scope**: results demonstrate cross-replicate generalisation across Day 4–5 runs in this specific cluster configuration, but do not establish production generalisation across different clusters, kernel versions, or unobserved workloads.
- **Throttling evidence**: CFS throttling evidence remains unknown; throttling-specific analysis is blocked.

## Results (Evaluated on Held-Out Test Partition)

| Model | Accuracy | Balanced accuracy | Macro-F1 |
|---|---:|---:|---:|
| logistic_regression | 0.750 | 0.758 | 0.735 |
| random_forest | 0.771 | 0.778 | 0.737 |
| dummy_stratified (reference) | 0.167 | 0.167 | 0.153 |

Label-shuffle control: mean macro-F1=0.218, std=0.102, max=0.482 over 20 repeats.

## Split Membership
### Test Runs (5):
- `increasing-low-r3-seed20261021-20261018-day5-04`
- `periodic-low-r4-seed20261017-20261018-day5-08`
- `random_spike-low-r4-seed20261017-20261018-day5-14`
- `spike-low-r4-seed20261017-20261018-day5-11`
- `stable-low-r4-seed20261019-day5-02`
### Train Runs (10):
- `increasing-low-r1-seed2026-20261014-day4-01`
- `increasing-low-r2-seed20261020-20261018-day5-03`
- `periodic-low-r1-seed20261014-day4-01`
- `periodic-low-r2-seed20261015-20261018-day5-06`
- `random_spike-low-r1-seed20261014-day4-01`
- `random_spike-low-r2-seed20261015-20261018-day5-12`
- `spike-low-r1-seed20261014-day4-01`
- `spike-low-r2-seed20261015-20261018-day5-09`
- `spike-low-r3-seed20261016-20261018-day5-10-retry01`
- `stable-low-r3-seed20261018-day5-01-retry01`

## Features

| Feature | Group | Why it is useful |
|---|---|---|
| `cpu_cv` | CPU variability | Std/mean CPU. |
| `cpu_rel_range` | CPU variability | (max-min)/mean CPU. |
| `cpu_rel_slope` | CPU trend | Window slope scaled by window length and mean CPU. |
| `cpu_trend_r2` | CPU trend | R-squared of the linear trend. |
| `cpu_half_logratio` | CPU trend | Log ratio between second-half and first-half CPU means. |
| `cpu_peak_to_mean` | CPU burstiness | Peak CPU relative to mean CPU. |
| `cpu_skew` | CPU shape | Skewness of CPU values. |
| `cpu_lag1_autocorr` | CPU smoothness | Lag-1 autocorrelation. |
| `cpu_diff_std_rel` | CPU smoothness | Std of 15 s CPU changes relative to mean. |
| `cpu_max_abs_diff_rel` | CPU burstiness | Largest 15 s CPU change relative to mean. |
| `cpu_zero_crossings` | CPU oscillation | Crossings of the window mean. |
| `cpu_lowfreq_power_frac` | CPU spectrum | Low-frequency spectral power fraction. |
| `cpu_hf_power_frac` | CPU spectrum | Higher-frequency spectral power fraction. |
| `mem_rel_range` | Memory | (max-min)/mean memory. |
| `mem_rel_slope` | Memory | Relative memory slope. |
| `mem_cpu_corr` | Memory | Correlation of memory and CPU inside the window. |

## Files
- `workload_classifier.joblib`: saved model + configuration.
- `workload_features.py`: exact feature-processing code used.
- `feature_class_means.csv`: mean features per class.
- `feature_weights.csv`: descriptive model feature weights/importances.
- `feature_config.json`: feature/window configuration.
- `classification_report.txt`: per-class precision/recall/F1 on test partition.
- `confusion_matrix.csv`: confusion matrix counts on test partition.
- `confusion_matrix.png`: confusion matrix image when matplotlib is installed.
- `metrics.json`: metrics, controls, and limitations.
- `run_manifest.json`: input hash and package versions.

## Reproducibility
Seed: 42. Python 3.14.4, scikit-learn 1.9.1, pandas 3.0.5, numpy 2.5.2.
