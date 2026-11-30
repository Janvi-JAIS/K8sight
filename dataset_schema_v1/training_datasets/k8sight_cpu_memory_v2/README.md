# K8sight CPU & Memory Classification Dataset (v2.0.0)

## Dataset Summary
- **Purpose**: `cpu_memory_classification`
- **Total Accepted Runs**: 37
- **Total Feature Windows**: 348
- **Window Configuration**: 8 samples at 15-second cadence (120-second window), stride 1
- **Split Design**: Stratified run-level partition (27 Train runs / 10 Test runs)
- **Train Windows**: 255
- **Test Windows**: 93

## Stratified Run-Level Split
Runs are partitioned strictly at the run level to prevent data leakage. No windows from a training run appear in the test set.

### Test Runs (10 runs, 2 per workload class):
- `stable-low-r10-seed2026110210-day7-05` (stable): 9 windows
- `stable-low-r4-seed20261019-day5-02` (stable): 10 windows
- `increasing-low-r3-seed20261021-20261018-day5-04` (increasing): 9 windows
- `increasing-low-r9-seed2026110215-day7-10` (increasing): 9 windows
- `periodic-low-r4-seed20261017-20261018-day5-08` (periodic): 10 windows
- `periodic-low-r8-seed2026110219-day7-14` (periodic): 9 windows
- `spike-low-r4-seed20261017-20261018-day5-11` (spike): 10 windows
- `spike-low-r8-seed2026110223-day7-18` (spike): 9 windows
- `random_spike-low-r4-seed20261017-20261018-day5-14` (random_spike): 9 windows
- `random_spike-low-r8-seed2026110227-day7-22` (random_spike): 9 windows

### Train Runs (27 runs):
- `stable-low-r3-seed20261018-day5-01-retry01` (stable): 9 windows
- `stable-low-r6-seed20261102-day7-01` (stable): 10 windows
- `stable-low-r7-seed2026110207-day7-02` (stable): 13 windows
- `stable-low-r8-seed2026110208-day7-03` (stable): 9 windows
- `stable-low-r9-seed2026110209-day7-04` (stable): 9 windows
- `increasing-low-r1-seed2026-20261014-day4-01` (increasing): 10 windows
- `increasing-low-r2-seed20261020-20261018-day5-03` (increasing): 10 windows
- `increasing-low-r5-seed2026110211-day7-06` (increasing): 9 windows
- `increasing-low-r6-seed2026110212-day7-07` (increasing): 9 windows
- `increasing-low-r7-seed2026110213-day7-08` (increasing): 9 windows
- `increasing-low-r8-seed2026110214-day7-09` (increasing): 9 windows
- `periodic-low-r1-seed20261014-day4-01` (periodic): 10 windows
- `periodic-low-r2-seed20261015-20261018-day5-06` (periodic): 9 windows
- `periodic-low-r5-seed2026110216-day7-11` (periodic): 9 windows
- `periodic-low-r6-seed2026110217-day7-12` (periodic): 10 windows
- `periodic-low-r7-seed2026110218-day7-13` (periodic): 10 windows
- `spike-low-r1-seed20261014-day4-01` (spike): 10 windows
- `spike-low-r2-seed20261015-20261018-day5-09` (spike): 9 windows
- `spike-low-r3-seed20261016-20261018-day5-10-retry01` (spike): 9 windows
- `spike-low-r5-seed2026110220-day7-15` (spike): 9 windows
- `spike-low-r6-seed2026110221-day7-16` (spike): 9 windows
- `spike-low-r7-seed2026110222-day7-17` (spike): 9 windows
- `random_spike-low-r1-seed20261014-day4-01` (random_spike): 9 windows
- `random_spike-low-r2-seed20261015-20261018-day5-12` (random_spike): 9 windows
- `random_spike-low-r5-seed2026110224-day7-19` (random_spike): 9 windows
- `random_spike-low-r6-seed2026110225-day7-20` (random_spike): 10 windows
- `random_spike-low-r7-seed2026110226-day7-21` (random_spike): 9 windows

## Class Distribution
| Workload Class | Train Windows | Test Windows | Total Windows |
| :--- | :---: | :---: | :---: |
| `stable` | 50 | 19 | 69 |
| `increasing` | 56 | 18 | 74 |
| `periodic` | 48 | 19 | 67 |
| `spike` | 55 | 19 | 74 |
| `random_spike` | 46 | 18 | 64 |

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
