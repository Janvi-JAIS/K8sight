# K8sight - CPU Forecaster (Stratified Run-Level Walk-Forward Evaluation)

Produced by `forecast_workload.py --dataset dataset_schema_v1/...`. Evaluates CPU forecasting across
15 accepted Day 4-5 runs using a stratified run-level train/test partition with zero run overlap.

## Evaluation Design & Methodology
- **Target metric**: `cpu_millicores` (memory is not forecast).
- **Forecast horizon**: 4 steps = 60 seconds (15-second cadence: 15s, 30s, 45s, and 60s).
- **Partitioning**: Stratified run-level partition (10 Train runs / 5 Held-out Test runs).
- **Phase isolation**: Strictly evaluates active workload observations. Pre-start baseline
  and cooldown observations are strictly excluded to avoid distribution mixing.
- **Run boundary isolation**: Windows and walk-forward sequences never cross run boundaries.
- **Model selection**: Evaluated on the train partition; selects simplest model within 5% tie margin of best MAE.
- **Held-out testing**: Selected models and candidate baselines are evaluated on independent held-out runs (1 per class).

## Held-Out Test Partition Results (All 4 Horizons Across 60-Second Window)

The headline metrics evaluate the complete multi-step trajectory using **112 selected-model test predictions across four horizons: 15, 30, 45, and 60 seconds** (28 forecast origins x 4 horizon steps).

| Workload Class | Test Run ID | Selected Model | Test MAE | Test RMSE | Naive MAE | Naive RMSE |
| :--- | :--- | :--- | :---:| :---:| :---:| :---:|
| `stable` | `stable-low-r4-seed20261019-day5-02` | **naive** | 53.83 mc | 64.58 mc | 53.83 mc | 64.58 mc |
| `increasing` | `increasing-low-r3-seed20261021-20261018-day5-04` | **drift** | 70.10 mc | 80.22 mc | 116.14 mc | 132.62 mc |
| `periodic` | `periodic-low-r4-seed20261017-20261018-day5-08` | **seasonal_naive** | 27.96 mc | 42.85 mc | 99.25 mc | 122.56 mc |
| `spike` | `spike-low-r4-seed20261017-20261018-day5-11` | **naive** | 101.68 mc | 117.58 mc | 101.68 mc | 117.58 mc |
| `random_spike` | `random_spike-low-r4-seed20261017-20261018-day5-14` | **naive** | 47.61 mc | 58.71 mc | 47.61 mc | 58.71 mc |

### Overall Held-Out Summary (All 4 Horizons, N = 112)
- **Pooled Test MAE**: **60.34 mc** (vs Naive: 83.84 mc; 28.0% error reduction)
- **Macro Test MAE**: **60.24 mc** (vs Naive: 83.71 mc; 28.0% error reduction)
- **Pooled Test RMSE**: **77.55 mc** (vs Naive: 104.07 mc; 25.5% error reduction)
- **Macro Test RMSE**: **72.79 mc** (vs Naive: 99.21 mc; 26.6% error reduction)

*Note: For the isolated 60-second horizon (Step 4 alone, N = 28), Pooled MAE is **59.90 mc** (vs Naive: 95.87 mc; 37.5% error reduction) and Macro MAE is **60.36 mc** (vs Naive: 96.76 mc; 37.6% error reduction).*

## Per-Step Test MAE (Lead-Time Error Progression)

| Workload Class | Step 1 (15s) | Step 2 (30s) | Step 3 (45s) | Step 4 (60s) |
| :--- | :---:| :---:| :---:| :---:|
| `stable` | 48.25 mc | 45.28 mc | 66.80 mc | 55.00 mc |
| `increasing` | 60.18 mc | 63.67 mc | 77.23 mc | 79.31 mc |
| `periodic` | 38.47 mc | 39.98 mc | 19.77 mc | 13.63 mc |
| `spike` | 132.89 mc | 63.98 mc | 110.42 mc | 99.44 mc |
| `random_spike` | 31.23 mc | 45.59 mc | 59.19 mc | 54.44 mc |

## Methodological Limitations
- **Forecast horizon**: Explicitly limited to 60s (4 steps). Experimental runs are ~10 minutes total,
  so longer horizons (15-20 minutes) cannot be backtested without collecting longer continuous runs.
- **Test sample count**: The test partition holds out exactly 1 run per class (5 test runs total). `walkforward_results.csv` contains **496 held-out test rows** because it includes multiple candidate models (`naive`, `drift`, `holt`, `arima`, and for periodic `seasonal_naive` & `holt_winters`). Filtering to the single winning model per pattern yields **112 selected-model test predictions** (28 origins x 4 horizons).
- **Memory forecasting**: Memory forecasting is not implemented; memory sizing relies on empirical percentiles.
- **Cluster scope**: Evaluation reflects Day 4-5 runs in this specific test environment; production traffic may exhibit different noise.

## Generated Artifacts
- `forecasters.joblib`: Dictionary of pattern -> fitted forecasting model for inference.
- `metrics.json`: Train selection metrics, held-out test metrics, step errors, and limitations.
- `walkforward_results.csv`: Row-level predictions for all walk-forward origins across train and test partitions (1,448 rows total, including 496 held-out test rows across candidate models and 112 selected-model predictions).
- `forecast_vs_actual.png`: Visual plot of observed test series vs forecasts.
- `run_manifest.json`: Exact input files, hashes, and package versions.
