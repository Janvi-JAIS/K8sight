# K8sight - CPU Forecaster V2 (Stratified Run-Level Walk-Forward Evaluation)

Produced by `forecast_workload.py --dataset dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2`. Evaluates CPU forecasting across **37 accepted runs** using the authoritative stratified run-level train/test partition with zero run overlap.

## Evaluation Design & Methodology
- **Dataset**: `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2` (37 runs: 27 Train runs / 10 Held-out Test runs).
- **Target metric**: `cpu_millicores` (memory is not forecast).
- **Forecast horizon**: 4 steps = 60 seconds (15-second cadence: 15s, 30s, 45s, and 60s).
- **Partitioning**: Stratified run-level partition (27 Train runs / 10 Held-out Test runs, exactly 2 test runs per class).
- **Phase isolation**: Strictly evaluates active workload observations. Pre-start baseline (120s) and cooldown (180s) observations are strictly excluded to avoid distribution mixing.
- **Run boundary isolation**: Windows and walk-forward sequences never cross run boundaries.
- **Model selection**: Evaluated strictly on the 27 training runs; selects simplest model within 5% tie margin of best MAE.
- **Held-out testing**: Selected models and candidate baselines are evaluated on the 10 independent held-out test runs.

---

## 1. Full Trajectory Test Results (All 4 Horizons Across 60-Second Window, N = 212)

The trajectory metrics evaluate the complete multi-step prediction path across 15, 30, 45, and 60 seconds (53 backtest origins x 4 horizon steps = 212 predictions).

| Workload Class | Held-Out Test Run IDs | Selected Model | Test MAE | Test RMSE | Naive Baseline MAE | Naive Baseline RMSE | Status vs Naive |
| :--- | :--- | :--- | :---:| :---:| :---:| :---:| :--- |
| `stable` | `stable-low-r4`, `stable-low-r10` | **naive** | 49.89 mc | 60.90 mc | 49.89 mc | 60.90 mc | Baseline selected (flat series) |
| `increasing` | `increasing-low-r3`, `increasing-low-r9` | **drift** | 98.25 mc | 117.74 mc | 100.60 mc | 115.05 mc | -2.3% error (linear tracking) |
| `periodic` | `periodic-low-r4`, `periodic-low-r8` | **seasonal_naive** | 51.66 mc | 82.44 mc | 66.77 mc | 93.87 mc | **-22.6% error** (cycle matching) |
| `spike` | `spike-low-r4`, `spike-low-r8` | **naive** | 83.19 mc | 99.83 mc | 83.19 mc | 99.83 mc | Baseline selected (unpredictable pulse) |
| `random_spike` | `random_spike-low-r4`, `random_spike-low-r8` | **naive** | 39.95 mc | 53.00 mc | 39.95 mc | 53.00 mc | Baseline selected (stochastic pulse) |

### Overall Full Trajectory Summary (N = 212)
- **Pooled Test MAE**: **64.42 mc** (vs Naive: 68.00 mc; -5.3% error reduction)
- **Macro Test MAE**: **64.59 mc** (vs Naive: 68.08 mc; -5.1% error reduction)
- **Pooled Test RMSE**: **85.99 mc** (vs Naive: 87.72 mc; -2.0% error reduction)
- **Macro Test RMSE**: **82.78 mc** (vs Naive: 84.53 mc; -2.1% error reduction)

---

## 2. Terminal 60-Second Horizon Results (Step 4 Alone, N = 53)

Evaluating strictly the terminal prediction at the 60-second mark (exactly the fourth prediction step across all 53 test origins):

| Workload Class | Selected Model | 60s Test MAE | 60s Test RMSE | Naive 60s MAE | Naive 60s RMSE | 60s Improvement vs Naive |
| :--- | :--- | :---:| :---:| :---:| :---:| :--- |
| `stable` | **naive** | 45.90 mc | 55.83 mc | 45.90 mc | 55.83 mc | 0.0% (persistence baseline) |
| `increasing` | **drift** | 109.38 mc | 127.72 mc | 135.06 mc | 147.43 mc | **-19.0% error** |
| `periodic` | **seasonal_naive** | 39.86 mc | 76.06 mc | 79.38 mc | 112.07 mc | **-49.8% error** |
| `spike` | **naive** | 80.10 mc | 91.91 mc | 80.10 mc | 91.91 mc | 0.0% (persistence baseline) |
| `random_spike` | **naive** | 50.43 mc | 71.02 mc | 50.43 mc | 71.02 mc | 0.0% (persistence baseline) |

### Overall Terminal 60-Second Horizon Summary (N = 53)
- **Pooled 60s Test MAE**: **64.57 mc** (vs Naive: 77.62 mc; **-16.8% error reduction**)
- **Macro 60s Test MAE**: **65.13 mc** (vs Naive: 78.17 mc; **-16.7% error reduction**)
- **Pooled 60s Test RMSE**: **87.35 mc** (vs Naive: 100.30 mc; **-12.9% error reduction**)
- **Macro 60s Test RMSE**: **84.51 mc** (vs Naive: 95.65 mc; **-11.6% error reduction**)

---

## 3. Lead-Time Error Progression (Per-Step Test MAE)

| Workload Class | Step 1 (+15s) | Step 2 (+30s) | Step 3 (+45s) | Step 4 (+60s) |
| :--- | :---:| :---:| :---:| :---:|
| `stable` (`naive`) | 42.01 mc | 53.74 mc | 57.92 mc | 45.90 mc |
| `increasing` (`drift`) | 84.94 mc | 94.43 mc | 104.25 mc | 109.38 mc |
| `periodic` (`seasonal_naive`) | 58.08 mc | 63.22 mc | 45.48 mc | 39.86 mc |
| `spike` (`naive`) | 101.49 mc | 68.32 mc | 82.86 mc | 80.10 mc |
| `random_spike` (`naive`) | 28.61 mc | 37.85 mc | 42.90 mc | 50.43 mc |

---

## 4. Evaluation Counts Breakdown

- **Total Runs Evaluated**: 37 runs
  - Train Partition: 27 runs (147 backtest origins, 2,576 candidate model predictions)
  - Held-Out Test Partition: 10 runs (53 backtest origins, 936 candidate model predictions)
- **Selected-Model Test Predictions**:
  - Full Trajectory (Steps 1–4): 212 predictions
  - Terminal Horizon (Step 4 alone): 53 predictions
- **Origins per Test Run**:
  - `stable-low-r4`: 6 origins | `stable-low-r10`: 5 origins
  - `increasing-low-r3`: 5 origins | `increasing-low-r9`: 5 origins
  - `periodic-low-r4`: 6 origins | `periodic-low-r8`: 5 origins
  - `spike-low-r4`: 6 origins | `spike-low-r8`: 5 origins
  - `random_spike-low-r4`: 5 origins | `random_spike-low-r8`: 5 origins

---

## 5. Limitations
- **Forecast horizon**: Explicitly limited to 60s (4 steps @ 15s cadence). Longer horizons (15-20 min) cannot be evaluated without collecting longer continuous runs.
- **Memory forecasting**: Memory forecasting is not implemented; memory sizing relies exclusively on empirical percentiles.
- **Cluster scope**: Evaluation reflects experimental runs on this cluster setup (`desktop-control-plane`); production traffic may exhibit different noise.

---

## 6. Generated Artifacts
- `forecasters.joblib`: Serialized dictionary of pattern -> fitted forecasting model for inference.
- `metrics.json`: Train selection metrics, held-out test metrics, terminal 60s metrics, step errors, and limitations.
- `walkforward_results.csv`: Row-level predictions for all walk-forward origins across train and test partitions (3,512 rows total, including 936 held-out test rows across candidate models and 212 selected-model predictions).
- `forecast_vs_actual.png`: Visual plot of observed test series vs forecasts.
- `run_manifest.json`: Exact input files, hashes, and package versions.
