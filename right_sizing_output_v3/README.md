# K8sight - Multi-Run Right-Sizing Decision Engine & Static Baseline Evaluation

Produced by `right_sizing_engine.py` using evaluated multi-run dataset `dataset_schema_v1`.
Aligns Functionality #7 (Static Allocation Baseline: actual deployed Kubernetes configuration) and Functionality #6 (Right-Sizing Decision Engine: dynamic CPU/memory recommendations with Reduce / Keep / Increase policy).

## Static Allocation Baseline (#7)
The static baseline is verified directly from `manifest.json` (`environment.resources`) across all 15 accepted runs:
- CPU: request `200m`, limit `500m`
- Memory: request `64Mi`, limit `128Mi`
- Data mode: `recorded_offline` (offline benchmark runs, not live cluster)

## Right-Sizing Decision Engine (#6)

**Inputs (read-only):**
- Dataset split mapping: `split_mapping.json` (10 train runs, 5 held-out test runs)
- Workload Classifier: `workload_classifier.joblib`
- CPU Forecasters: `forecasters.joblib`

**Formulas:**
```
CPU request  = max(MIN_CPU_MC=10, round_up_to_10m(
                 max(P90_cpu_hist, forecast_mean_next_60s) * (1 + 0.15)))
CPU limit    = max(CPU_request, round_up_to_10m(
                 max(P99_cpu_hist, forecast_max_next_60s, CPU_request) * (1 + 0.3)))

Memory request = max(MIN_MEM_MIB=16, round_up_to_5Mi(P90_mem_hist * (1 + 0.15)))
Memory limit   = max(Memory_request, round_up_to_5Mi(max(P99_mem_hist, max_mem_hist) * (1 + 0.3)))
```
- Request margin: 15%. Limit margin: 30%.
- Memory has **NO forecaster**: recommendations are historical-percentile only, explicitly marked.

## Decision Policy & Safety Gates
- **Increase**: Triggered if observed CPU throttle risk > 0, memory OOM risk > 0, recommended request/limit exceeds baseline by >= +10%, or forecast max > baseline limit.
- **Reduce**: Candidate if recommended CPU request change <= -15%. Strict safety gates must all be satisfied:
  1. Observation window >= 12 samples (3 minutes at 15s cadence).
  2. Zero active throttling (0.0) and zero active OOM risk (0.0).
  3. Workload classifier confidence (majority share) >= 60%.
  4. Workload pattern is not volatile (neither `spike` nor `random_spike`).
  5. Classification and forecasting succeeded without error.
- **Keep**: Baseline is adequate (within deadband -15% to +10%), OR candidate reduction held at Keep due to unsatisfied safety gate.

## Results by Workload Pattern (Held-out Test Partition)

| Pattern | Test Run ID | Static CPU | Rec CPU | Throttle% | CPU Action | Static Mem | Rec Mem | Mem Action | Overall Action | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| stable | `stable-low-r4-seed20261019-day5-02` | 200m/500m | 680m/890m | 0.0% | Increase | 64Mi/128Mi | 25Mi/25Mi | Reduce | **Increase** | static under-provisioned (increase required) |
| increasing | `increasing-low-r9-seed2026110215-day7-10` | 200m/500m | 680m/890m | 0.0% | Increase | 64Mi/128Mi | 25Mi/30Mi | Reduce | **Increase** | static under-provisioned (increase required) |
| periodic | `periodic-low-r8-seed2026110219-day7-14` | 200m/500m | 580m/760m | 10.0% | Increase | 64Mi/128Mi | 35Mi/40Mi | Reduce | **Increase** | static under-provisioned (increase required) |
| spike | `spike-low-r8-seed2026110223-day7-18` | 200m/500m | 570m/750m | 0.0% | Increase | 64Mi/128Mi | 45Mi/50Mi | Reduce | **Increase** | static under-provisioned (increase required) |
| random_spike | `random_spike-low-r8-seed2026110227-day7-22` | 200m/500m | 570m/750m | 0.0% | Increase | 64Mi/128Mi | 40Mi/45Mi | Reduce | **Increase** | static under-provisioned (increase required) |

## Action Explanations (Test Partition)
- **stable**: Resource increase required: Recommended CPU request exceeds baseline by +240.0% (>= +10.0%); Recommended CPU limit exceeds baseline by +78.0% (>= +10.0%); Forecast max CPU (609.0m) exceeds baseline limit (500m)
- **increasing**: Resource increase required: Recommended CPU request exceeds baseline by +240.0% (>= +10.0%); Recommended CPU limit exceeds baseline by +78.0% (>= +10.0%); Forecast max CPU (612.3m) exceeds baseline limit (500m) Warnings: ['Window-vote agreement (0.54) below 0.60 threshold; CPU reduction inhibited.']
- **periodic**: Resource increase required: CPU limit-exceedance proxy on baseline limit (10.0% samples over limit [throttling proxy]); Recommended CPU request exceeds baseline by +190.0% (>= +10.0%); Recommended CPU limit exceeds baseline by +52.0% (>= +10.0%) Warnings: ['Window-vote agreement (0.54) below 0.60 threshold; CPU reduction inhibited.']
- **spike**: Resource increase required: Recommended CPU request exceeds baseline by +185.0% (>= +10.0%); Recommended CPU limit exceeds baseline by +50.0% (>= +10.0%) Warnings: ["Workload classified as burst-prone 'spike'; CPU reduction inhibited to prevent throttle risk."]
- **random_spike**: Resource increase required: Recommended CPU request exceeds baseline by +185.0% (>= +10.0%); Recommended CPU limit exceeds baseline by +50.0% (>= +10.0%) Warnings: ["Workload classified as burst-prone 'random_spike'; CPU reduction inhibited to prevent throttle risk."]

## Partition Summary Across All 15 Runs
- **Train Partition (27 runs)**: {'Increase': 27}
- **Held-out Test Partition (10 runs)**: {'Increase': 10}

## Limitations
- Memory is historical-percentile only; no memory forecaster exists (forecasting scoped to CPU).
- Recommendations are evaluated on recorded offline multi-run benchmarks; live cluster recommendations require live Kubernetes API / metrics-server observations.
- Forecast horizon is 60 seconds (4 steps @ 15s cadence); longer horizons (e.g. 15-20 min) are not evaluated or supported on these runs.
- Safety margins (15% request / 30% limit) and action thresholds are fixed defaults, not tuned to an explicit SLO.
- Active workload phase isolated: pre-start baseline and cooldown observations are excluded from sizing percentiles.

## Files
- `static_baseline.json` - the fixed, currently-deployed Kubernetes CPU/memory request and limit
- `recommendations.json` - per-pattern recommended request/limit, the two estimates behind each, and the formula
- `recommendations.csv` - the same recommendations in a flat table
- `run_recommendations.csv` - per-run recommendations across all evaluated runs (train & test)
- `comparison.csv` - static vs recommended per pattern, % change, throttle/OOM risk, waste, verdict
- `run_comparison.csv` - static vs recommended per run, % change, throttle/OOM risk, waste, verdict
- `metrics.json` - everything above in one file, plus methodology and limitations
- `README.md` - this document
- `run_manifest.json` - input hashes, run IDs, and library versions

## Reproducibility
Python 3.14.4, pandas 3.0.5, numpy 2.5.2, joblib 1.6.0. Deterministic given the same inputs.
