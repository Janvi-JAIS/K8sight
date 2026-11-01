# K8sight CPU & Memory Classification Dataset (v1.0.0)

## Dataset Summary
- **Purpose**: `cpu_memory_classification`
- **Total Accepted Runs**: 15
- **Total Feature Windows**: 142
- **Window Configuration**: 8 samples at 15-second cadence (120-second window), stride 1
- **Split Design**: Stratified run-level partition (10 Train runs / 5 Test runs)
- **Train Windows**: 94
- **Test Windows**: 48

## Stratified Run-Level Split
Runs are partitioned strictly at the run level to prevent data leakage. No windows from a training run appear in the test set.

### Test Runs (5 runs, 1 per workload class):
- `increasing-low-r3-seed20261021-20261018-day5-04` (increasing): 9 windows
- `periodic-low-r4-seed20261017-20261018-day5-08` (periodic): 10 windows
- `random_spike-low-r4-seed20261017-20261018-day5-14` (random_spike): 9 windows
- `spike-low-r4-seed20261017-20261018-day5-11` (spike): 10 windows
- `stable-low-r4-seed20261019-day5-02` (stable): 10 windows

### Train Runs (10 runs):
- `increasing-low-r1-seed2026-20261014-day4-01` (increasing): 10 windows
- `increasing-low-r2-seed20261020-20261018-day5-03` (increasing): 10 windows
- `periodic-low-r1-seed20261014-day4-01` (periodic): 10 windows
- `periodic-low-r2-seed20261015-20261018-day5-06` (periodic): 9 windows
- `random_spike-low-r1-seed20261014-day4-01` (random_spike): 9 windows
- `random_spike-low-r2-seed20261015-20261018-day5-12` (random_spike): 9 windows
- `spike-low-r1-seed20261014-day4-01` (spike): 10 windows
- `spike-low-r2-seed20261015-20261018-day5-09` (spike): 9 windows
- `spike-low-r3-seed20261016-20261018-day5-10-retry01` (spike): 9 windows
- `stable-low-r3-seed20261018-day5-01-retry01` (stable): 9 windows

## Class Distribution
| Workload Class | Train Windows | Test Windows | Total Windows |
| :--- | :---: | :---: | :---: |
| `increasing` | 20 | 9 | 29 |
| `periodic` | 19 | 10 | 29 |
| `random_spike` | 18 | 9 | 27 |
| `spike` | 28 | 10 | 38 |
| `stable` | 9 | 10 | 19 |

## Features (16)
The feature set matches `train_workload_classifier.py`:
- `cpu_cv`
- `cpu_rel_range`
- `cpu_rel_slope`
- `cpu_trend_r2`
- `cpu_half_logratio`
- `cpu_peak_to_mean`
- `cpu_skew`
- `cpu_lag1_autocorr`
- `cpu_diff_std_rel`
- `cpu_max_abs_diff_rel`
- `cpu_zero_crossings`
- `cpu_lowfreq_power_frac`
- `cpu_hf_power_frac`
- `mem_rel_range`
- `mem_rel_slope`
- `mem_cpu_corr`
