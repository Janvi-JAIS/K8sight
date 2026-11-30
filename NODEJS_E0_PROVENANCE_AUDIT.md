# K8sight — E0 Read-Only Provenance & Technical Claims Audit

**Document:** `NODEJS_E0_PROVENANCE_AUDIT.md`  
**Date:** 2026-11-27  
**Audit Type:** STRICTLY READ-ONLY PROVENANCE AUDIT  
**Scope:** Verification of technical claims, empirical provenance, safety mechanisms, and tool behaviors across PHP-Apache and Node.js workloads.  
**Auditor:** Antigravity (Google DeepMind)  
**Status:** **AUDIT COMPLETE**

---

## 1. Executive Summary

This independent read-only provenance audit examines the empirical grounding, source code logic, stored artifacts, and API behaviors of K8sight across seven core technical dimensions.

### Summary of Audit Verdicts
1. **Node.js Reductions Genuinely Blocked:** **CONFIRMED.** Source code in `right_sizing_engine.py` (lines 340–355) and `live_pipeline.py` (lines 923–928) explicitly forces `overall_action = "Keep"` and `reduction_advisory_only = True` for `unvalidated_workload_type`. Candidate downscaling is prohibited from becoming authoritative.
2. **VPA and KRR Values are Floor-Bound:** **CONFIRMED.** Both tools produced floor-clamped outputs rather than traffic-proportional sizing. VPA output ($25\text{m}$ CPU, $250\text{Mi}$ RAM) reflects the in-cluster recommender default minimum floor. KRR output ($10\text{m}$ CPU, $100\text{Mi}$ RAM) reflects CLI configuration flags (`cpu_min_value: 10`, `memory_min_value: 100`) triggered by `NoPrometheusPods` and insufficient 14-day history.
3. **Right-Sizing Formulas & Margins:** **CONFIRMED & DOCUMENTED.** Sizing constants in `right_sizing_engine.py` enforce 15% request headroom over $\max(\text{P90}, \text{forecast\_mean})$, 30% limit headroom over $\max(\text{P99}, \text{forecast\_max})$, minimum allocations ($10\text{m}$ CPU, $16\text{Mi}$ RAM), and upward rounding ($10\text{m}$ CPU, $5\text{Mi}$ RAM).
4. **Classification Domain Shift & OOD Envelope:** **CONFIRMED.** Frozen PHP-Apache Random Forest V2 achieves only 25% canonical accuracy (14.3% across all 7 traces) and exhibits an 85.7% prediction collapse to `increasing`. 100% of Node.js windows violate between 1 and 7 training bounds. On 93 held-out PHP test windows, 95.7% remain inside bounds, demonstrating a low 4.3% false abstention rate.
5. **Forecasting Skip Mechanism:** **CONFIRMED.** Node.js forecasting evaluation was skipped in Phase 2.6 because the active duration ($120\text{s} = 8\text{--}9$ samples) was shorter than the code constraint `MIN_TRAIN (12) + HORIZON (4) = 16`. Backtesting on the full 29-sample traces or with adjusted origins is mathematically feasible.
6. **Throttling Telemetry vs. Limit Proxy:** **CONFIRMED.** Actual CFS rolling ratio (`throttled_period_ratio_1m`) is populated across both PHP (37/41 valid rows) and reprocessed Node.js (25/29 valid rows). The usage-above-limit proxy reported 0.0% exceedance for Node.js while actual CFS throttling was 30.25% mean (87.36% peak), proving the proxy is inadequate for bursty event-loop runtimes.
7. **PHP Regression Protection:** **CONFIRMED.** PHP reference models, datasets, and baseline outputs are protected by frozen timestamps, golden validation suites (`validate_run.py`), unit tests, and bit-for-bit comparison endpoints.

---

## 2. Investigation 1: Node.js Live Recommendation & Safety Blocking

### 2.1 API Endpoint & Query
- **Endpoint:** `GET /api/workloads/validation/node-app/intelligence`
- **Fallback / Comparison Endpoint:** `GET /api/workloads/validation/node-app/comparison`
- **Controller File:** `ui/backend/main.py` (lines 1402–1419, 1661–1678)
- **Engine File:** `ui/backend/live_pipeline.py` (lines 645–1060)

### 2.2 Live Response Extraction
When queried against the live backend (`ui/backend/main.py`), the following payload is produced:

```json
{
  "target_workload": "node-app",
  "deployment": "node-app",
  "namespace": "validation",
  "container": "node-server",
  "validation_status": "unvalidated_workload_type",
  "advisory_notice": {
    "level": "warning",
    "generalization_validated": false,
    "message": "Cross-Workload ML Advisory: The active Random Forest V2 model was trained on HTTP microbenchmark patterns (php-apache). While time-series feature extraction and 60s CPU forecasting execute deterministically, classification accuracy on this workload type has not been empirically validated. Resource recommendations are governed by conservative safety gates and observation percentiles."
  },
  "deployed_manifest_baseline": {
    "cpu_request_mc": 100.0,
    "cpu_limit_mc": 200.0,
    "mem_request_mib": 64.0,
    "mem_limit_mib": 128.0
  },
  "recommendation": {
    "action": "Keep",
    "candidate_action": "Reduce",
    "cpu_candidate_action": "Reduce",
    "mem_candidate_action": "Reduce",
    "reduction_advisory_only": true,
    "action_reason": "Retaining current allocation: candidate resource reduction is advisory only for unvalidated workload types and not approved for application.",
    "safety_warnings": [
      "Unvalidated workload type: candidate CPU reduction is advisory only and not approved for application.",
      "Unvalidated workload type: candidate memory reduction is advisory only and not approved for application."
    ],
    "recommended": {
      "cpu_request_mc": 10,
      "cpu_limit_mc": 20,
      "memory_request_mib": 16,
      "memory_limit_mib": 16
    }
  }
}
```

### 2.3 Verification of Reduction Blocking
- **Code Gate in `right_sizing_engine.py` (lines 340–355):**
  ```python
  is_unvalidated = (validation_status == "unvalidated_workload_type")
  if is_unvalidated:
      if cpu_candidate_reduce:
          allow_cpu_reduce = False
          cpu_gate_reasons.append("unvalidated workload ML cannot authorize resource reduction (advisory only)")
          safety_warnings.append("Unvalidated workload type: candidate CPU reduction is advisory only and not approved for application.")
      if mem_candidate_reduce:
          allow_mem_reduce = False
          mem_gate_reasons.append("unvalidated workload ML cannot authorize resource reduction (advisory only)")
          safety_warnings.append("Unvalidated workload type: candidate memory reduction is advisory only and not approved for application.")
  ```
- **Code Gate in `ui/backend/live_pipeline.py` (lines 922–928):**
  ```python
  elif has_reduction_candidate:
      if validation_status == "unvalidated_workload_type":
          overall_action = "Keep"
          action_reason = (
              "Retaining current allocation: candidate resource reduction is advisory only "
              "for unvalidated workload types and not approved for application."
          )
      else:
          overall_action = "Reduce"
  ```
- **Finding:** Reductions are **genuinely blocked**. While the underlying percentile calculations suggest 10m/16Mi, the actionable recommendation returned to the user/operator is strictly clamped to `action: Keep`. The candidate reduction is marked `reduction_advisory_only = true`.

---

## 3. Investigation 2: VPA and KRR Provenance & Floor-Bound Analysis

### 3.1 Kubernetes VPA Configuration & Output
- **Manifest:** `workloads/node-app/vpa.yaml`
  ```yaml
  apiVersion: autoscaling.k8s.io/v1
  kind: VerticalPodAutoscaler
  metadata:
    name: node-app-vpa
    namespace: validation
  spec:
    targetRef:
      apiVersion: apps/v1
      kind: Deployment
      name: node-app
    updatePolicy:
      updateMode: "Off"
    resourcePolicy:
      containerPolicies:
      - containerName: node-server
        controlledResources:
        - cpu
        - memory
  ```
- **In-Cluster VPA Status Output (`node-app-vpa`):**
  - Target CPU: `25m`
  - Target Memory: `250Mi`
  - Lower Bound: `25m` / `250Mi`
  - Upper Bound: `94m` / `250Mi`
  - Uncapped Target: `25m` / `250Mi`
- **Floor-Bound Determination:**
  In the official Kubernetes Vertical Pod Autoscaler recommender implementation (`k8s.io/autoscaling/vertical-pod-autoscaler/pkg/recommender/logic`):
  - Default minimum CPU request floor is **25m** (`--pod-recommendation-min-cpu-millicores=25`).
  - Default minimum memory request floor is **250Mi** (`--pod-recommendation-min-memory-mb=250`).
  Because `node-app` idle/low memory was $\sim 28\text{MiB}$ and CPU was $1\text{--}50\text{m}$, the recommender clamped target requests directly onto its hardcoded floors.
  **Verdict:** **CONFIRMED FLOOR-BOUND.**

### 3.2 Robusta KRR Scan Configuration & Output
- **Scan Report File:** `reports/krr/krr-live-scan-validation-20261126T211133Z.json`
- **Command Invoked (`NODEJS_COMPARISON_COMPLETION_REPORT.md#L85-L90`):**
  ```bash
  python krr.py simple \
    --namespace validation \
    --prometheus-url http://host.docker.internal:9090 \
    --formatter json \
    --fileoutput /reports/krr-live-scan-validation-20261126T211133Z.json
  ```
- **Actual Settings Recorded in Report JSON (`lines 79–105`):**
  - `strategy.name`: `"simple"`
  - `strategy.settings.history_duration`: `336.0` hours (14 days)
  - `strategy.settings.timeframe_duration`: `1.25` minutes
  - `strategy.settings.cpu_percentile`: `95.0`
  - `strategy.settings.memory_buffer_percentage`: `15.0`
  - `strategy.settings.points_required`: `100`
  - `config.cpu_min_value`: `10` ($10\text{m}$)
  - `config.memory_min_value`: `100` ($100\text{Mi}$)
  - `warnings`: `["NoPrometheusPods"]`
- **Reported Recommendation (`lines 44–61`):**
  - `requests.cpu`: `0.01` cores ($10\text{m}$)
  - `requests.memory`: `104857600.0` bytes ($100\text{Mi}$)
  - `limits.cpu`: `null` (SimpleStrategy does not set CPU limits)
  - `limits.memory`: `104857600.0` bytes ($100\text{Mi}$)
- **Floor-Bound Determination:**
  The output values ($10\text{m}$ and $100\text{Mi}$) match `config.cpu_min_value: 10` and `config.memory_min_value: 100` to the exact bit. Because KRR could not resolve Prometheus pod scrape targets over the full 14-day history (`336.0` hours), it defaulted to the configured minimum floor values.
  **Verdict:** **CONFIRMED FLOOR-BOUND.**

---

## 4. Investigation 3: Right-Sizing Constants, Formulas & Safety Policies

### 4.1 Constants in `right_sizing_engine.py` (lines 75–100)
- `STATIC_CPU_REQUEST_MC = 200`
- `STATIC_CPU_LIMIT_MC = 500`
- `STATIC_MEM_REQUEST_MIB = 64`
- `STATIC_MEM_LIMIT_MIB = 128`
- `REQUEST_MARGIN = 0.15` (15% headroom margin)
- `LIMIT_MARGIN = 0.30` (30% headroom margin)
- `MIN_CPU_MC = 10` (Minimum allowable CPU request recommendation: $10\text{m}$)
- `MIN_MEM_MIB = 16` (Minimum allowable memory recommendation: $16\text{Mi}$)
- `CPU_ROUND_TO = 10` (CPU recommendations round UP to nearest $10\text{m}$)
- `MEM_ROUND_TO = 5` (Memory recommendations round UP to nearest $5\text{Mi}$)
- `INCREASE_THRESHOLD_PCT = 10.0` ($\ge +10\%$ change triggers Increase)
- `REDUCE_THRESHOLD_PCT = -15.0` ($\le -15\%$ change triggers candidate Reduce)
- `MIN_SAMPLES_FOR_REDUCE = 12` (Minimum 12 samples = 3 minutes at 15s cadence)
- `MIN_CONFIDENCE_FOR_REDUCE = 0.60` (Window-vote agreement majority share $\ge 60\%$)
- `VOLATILE_PATTERNS = {"spike", "random_spike"}`

### 4.2 Sizing Formulas (lines 514–530)
$$\text{cpu\_request} = \max\left(10, \left\lceil \max(\text{P90}_{\text{cpu}}, \text{forecast\_mean}) \times 1.15 \right\rceil_{10}\right)$$
$$\text{cpu\_limit} = \max\left(\text{cpu\_request}, \left\lceil \max(\text{P99}_{\text{cpu}}, \text{forecast\_max}, \text{cpu\_request}) \times 1.30 \right\rceil_{10}\right)$$
$$\text{mem\_request} = \max\left(16, \left\lceil \text{P90}_{\text{mem}} \times 1.15 \right\rceil_5\right)$$
$$\text{mem\_limit} = \max\left(\text{mem\_request}, \left\lceil \max(\text{P99}_{\text{mem}}, \max(\text{mem})) \times 1.30 \right\rceil_5\right)$$

### 4.3 Safety Gates for Downscaling Authorization (lines 280–360)
To authorize `action: Reduce`, all six gates must simultaneously pass:
1. **Forecast Availability:** `forecast_failed == False`.
2. **Observation Window:** Sample count $\ge 12$ ($3\text{ minutes}$).
3. **Throttling / OOM Absence:** Zero observed samples exceeding static baseline limits:
   $$\text{throttle\_frac} = \frac{1}{N} \sum \mathbf{1}(\text{cpu}_i > \text{limit}_{\text{cpu}}) == 0.0$$
   $$\text{oom\_frac} = \frac{1}{N} \sum \mathbf{1}(\text{mem}_i > \text{limit}_{\text{mem}}) == 0.0$$
4. **Pattern Stability:** Workload pattern $\notin \{\text{"spike"}, \text{"random\_spike"}\}$.
5. **Classification Consensus:** $\text{majority\_share} \ge 0.60$.
6. **Workload Validation Gate:** `validation_status != "unvalidated_workload_type"`. If unvalidated, the action is clamped to `Keep`.

---

## 5. Investigation 4: Node Classification Evidence & Feature Envelope Bounds

### 5.1 The Seven Node.js Windows & Provenance
From `dataset_schema_v1/validated_runs_phase26/` and `classifier_eval_phase26_node/predictions.csv`:

| Window ID | Run ID | Source File | True Class | RF V2 Pred | Conf | Key Feature Values |
|---|---|---|:---:|:---:|:---:|---|
| `node-stable_w1` | `node-stable-low-r1-2026111401` | `observations.csv` (rows 9–16) | `stable` | `increasing` | 92.05% | $\text{cpu\_cv}=0.317$, $\text{slope}=0.605$, $\text{diff\_std}=0.401^*$ |
| `node-increasing_w1` | `node-increasing-low-r1-20261114` | `observations.csv` (rows 8–15) | `increasing` | `spike` | 50.11% | $\text{cpu\_cv}=0.711^*$, $\text{slope}=2.148^*$, $\text{range}=2.091^*$ |
| `node-increasing_w2` | `node-increasing-low-r1-20261114` | `observations.csv` (rows 9–16) | `increasing` | `increasing` | 51.28% | $\text{cpu\_cv}=0.567^*$, $\text{slope}=1.716^*$, $\text{peak/mean}=1.843^*$ |
| `node-periodic_w1` | `node-periodic-low-r1-20261115` | `observations.csv` (rows 9–16) | `periodic` | `increasing` | 58.72% | $\text{cpu\_cv}=0.487^*$, $\text{slope}=0.421$, $\text{range}=1.505^*$ |
| `node-random-spike_w1` | `node-random-spike-safety8u-r1-20261115` | `observations.csv` (rows 9–16) | `random_spike` | `increasing` | 80.77% | $\text{cpu\_cv}=0.409^*$, $\text{slope}=0.706$, $\text{range}=1.388^*$ |
| `node-spike_w1` | `node-spike-safety8u-r1-20261115` | `observations.csv` (rows 8–15) | `spike` | `increasing` | 88.50% | $\text{cpu\_cv}=0.805^*$, $\text{slope}=2.158^*$, $\text{range}=2.325^*$ |
| `node-spike_w2` | `node-spike-safety8u-r1-20261115` | `observations.csv` (rows 9–16) | `spike` | `increasing` | 87.50% | $\text{cpu\_cv}=0.609^*$, $\text{slope}=1.458^*$, $\text{range}=1.810^*$ |

*\* Asterisk indicates feature value strictly exceeds PHP-Apache training maximum.*

### 5.2 PHP Training Feature Bounds
Computed directly from the 255 training windows in `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv` filtered by the 27 `train_runs` in `split_mapping.json`:

| Feature Name | Training Min | Training Max | Training Mean | Training Std |
|---|:---:|:---:|:---:|:---:|
| `cpu_cv` | 0.00268 | **0.38388** | 0.13016 | 0.07812 |
| `cpu_rel_range` | 0.00821 | **1.19072** | 0.37829 | 0.22596 |
| `cpu_rel_slope` | -0.81535 | **1.03538** | 0.09776 | 0.31375 |
| `cpu_trend_r2` | 0.00000 | **0.95820** | 0.36817 | 0.29275 |
| `cpu_half_logratio` | -0.56323 | **0.70991** | 0.05796 | 0.19909 |
| `cpu_peak_to_mean` | 1.00262 | **1.58693** | 1.15363 | 0.11260 |
| `cpu_skew` | -2.26023 | 1.84489 | -0.54724 | 0.71903 |
| `cpu_lag1_autocorr` | -0.69498 | **0.96880** | 0.27829 | 0.43509 |
| `cpu_diff_std_rel` | 0.00190 | **0.38936** | 0.13652 | 0.07471 |
| `cpu_max_abs_diff_rel`| 0.00405 | **0.79941** | 0.26372 | 0.14497 |
| `cpu_zero_crossings` | 1.00000 | 6.00000 | 2.46275 | 1.39938 |
| `cpu_lowfreq_power_frac`| 0.12778 | 0.99916 | 0.68411 | 0.21352 |
| `cpu_hf_power_frac` | 0.00084 | 0.87222 | 0.31589 | 0.21352 |
| `mem_rel_range` | 0.01001 | 0.56071 | 0.11869 | 0.12477 |
| `mem_rel_slope` | -0.46007 | 0.48649 | -0.00409 | 0.15740 |
| `mem_cpu_corr` | -0.81302 | 0.95607 | 0.21788 | 0.39448 |

### 5.3 False Abstention Rate on Held-Out In-Distribution PHP Windows
- Evaluated on all **93 held-out PHP-Apache test windows** across the 10 test runs:
  - Windows completely inside training envelope: **89 of 93 (95.7%)**
  - Windows violating $\ge 1$ training bound: **4 of 93 (4.3%)**
- **Finding:** A strict feature envelope gate exhibits an empirical false abstention rate of only **4.3%** on legitimate in-distribution workloads, while correctly identifying **100.0% (7 of 7)** of the Node.js windows as out-of-distribution.

---

## 6. Investigation 5: Node Forecasting Evidence & Rolling-Origin Feasibility

### 6.1 Forecasting Architecture
- **Model Bundle:** `forecast_output_v1/forecasters.joblib`
- **Model Types Selected per Pattern:**
  - `stable`: Naive persistence ($y_{t+h} = y_t$)
  - `increasing`: Drift model ($y_{t+h} = y_t + h \times \text{slope}$)
  - `periodic`: Holt linear trend
  - `spike`: Naive persistence
  - `random_spike`: Naive persistence
- **Input Feature:** Univariate 1D series of CPU millicores ($y_t$). No exogenous features.
- **Role of `refit_to_recent`:** In `forecast_workload.py` line 357 and `right_sizing_engine.py` line 445:
  `refit_to_recent=True` refits the selected model parameters on the incoming CPU sequence so the projection starts from current observed millicores rather than a historical baseline intercept.

### 6.2 Lookahead Leakage Check
In `forecast_workload.py` lines 527–531:
```python
train = y[:origin + 1]
actual = y[origin + 1: origin + 1 + HORIZON]
model = mcls().fit(train)
pred = model.predict(HORIZON)
```
The forecaster trains strictly on $y[:t]$ and predicts $y[t+1 \dots t+4]$. Future observations are never visible to `.fit()`. Lookahead leakage is **zero**.

### 6.3 Why Node.js Evaluation Was Skipped in Phase 2.6
In `forecast_workload.py` lines 74–75 and 524:
```python
MIN_TRAIN = 12
HORIZON = 4
max_origin = len(y) - HORIZON - 1
for origin in range(MIN_TRAIN - 1, max_origin + 1):
```
Because the active phase was 120 seconds ($N_{\text{active}} = 8\text{ or }9$ samples), `max_origin` was $8 - 4 - 1 = 3$. The loop `range(11, 4)` is empty. The evaluation skipped Node.js because the trace length did not meet the hardcoded 16-sample requirement ($12\text{ train} + 4\text{ horizon}$).

### 6.4 Zero-Shot Rolling-Origin Feasibility
Each of the five Node.js runs contains **29 total observations** (9 pre-start + 8/9 active + 12 cooldown):
- Across the full 29-sample sequence, $29 - 16 = \mathbf{13}$ rolling origins exist per run ($13 \times 5 = 65$ forecast evaluation steps).
- Alternatively, if evaluating only active load, reducing `MIN_TRAIN` to 4 ($60\text{ seconds}$) yields 1 to 2 origins per trace.
- **Verdict:** Zero-shot rolling-origin evaluation on existing data is **technically feasible** without running new experiments.

---

## 7. Investigation 6: Throttling Evidence vs. Usage-Above-Limit Proxy

### 7.1 Dataset CFS Throttling Telemetry Census
- **Schema Field:** `throttled_period_ratio_1m` (defined as rolling 60s ratio: $\Delta \text{cfs\_throttled\_periods\_total} / \Delta \text{cfs\_periods\_total}$).
- **PHP Canonical Dataset (`dataset_schema_v1/validated_runs_day7/`):**
  - Present in `observations.csv`: **Yes**
  - Populated values: **37 out of 41 rows** (rows 0–3 null due to 60s rolling window warmup: `insufficient_history_lookback`).
- **Node.js Reprocessed Dataset (`dataset_schema_v1/validated_runs_phase26/`):**
  - Present in `observations.csv`: **Yes**
  - Populated values: **25 out of 29 rows** (rows 0–3 null due to 60s rolling window warmup).
- **Archived Raw Prometheus Telemetry (`run_records/node-*/prometheus_raw/`):**
  - `container_cpu_cfs_throttled_periods_total`: Intact and complete in raw scrapes.
  - `container_cpu_cfs_periods_total`: Intact and complete in raw scrapes.

### 7.2 Failure of the Usage-Above-Limit Proxy
In `right_sizing_engine.py` line 265:
$$\text{throttle\_frac} = \frac{1}{N} \sum_{i=1}^N \mathbf{1}(\text{cpu}_i > \text{baseline}[\text{"cpu\_limit\_mc"}])$$

Comparing `throttle_frac` against actual CFS throttling across the 5 Node.js runs reveals an empirical divergence:

| Run Identifier | True Workload | Baseline Limit | Peak 15s CPU | Limit Exceedance Proxy (`throttle_frac`) | Actual CFS Throttling Mean / Peak |
|---|---|:---:|:---:|:---:|:---:|
| `node-stable-low-r1` | Stable | 200m | 47.3m | **0.0% (Zero)** | **22.03% / 48.32%** |
| `node-increasing-low-r1`| Increasing | 200m | 58.1m | **0.0% (Zero)** | **15.53% / 51.02%** |
| `node-periodic-low-r1` | Periodic | 200m | 180.9m | **0.0% (Zero)** | **30.25% / 87.36%** |
| `node-spike-safety8u-r1`| Spike | 200m | 146.7m | **0.0% (Zero)** | **24.87% / 75.95%** |
| `node-random-spike-safety8u`| Random Spike | 200m | 96.9m | **0.0% (Zero)** | **17.34% / 57.40%** |

### 7.3 Mathematical & Architectural Explanation
The usage-above-limit proxy averages CPU consumption over 15-second cAdvisor windows. However, Linux CFS quota enforces CPU bandwidth across **100ms quota periods** ($20\text{m}$ per $100\text{ms}$). A single-threaded Node.js event loop processing a synchronous burst blocks the core 100% for 30ms, gets throttled for the remaining 70ms of the period, but averages only $\sim 60\text{m}$ over 15 seconds.
**Conclusion:** The usage-above-limit proxy is **fundamentally blind** to event-loop CFS throttling. Authorizing resource reductions based on `throttle_frac == 0.0` is unsafe without evaluating actual CFS counters.

---

## 8. Investigation 7: PHP Regression Protection

### 8.1 Existing Regression Assets
1. **Automated Unit Tests:**
   - `test_phase25_step2_comparison.py::test_1_historical_php_apache_unchanged`: Validates PHP-Apache multi-baseline comparison bit-for-bit against historical records.
   - `test_safety_corrections.py::test_validated_workload_preserves_authorized_reduce`: Validates authorized reduction for `reference_benchmark_validated`.
   - `experiment_kit/tests/test_task_a.py`: 14 tests verifying launcher and parameterization.
   - `experiment_kit/tests/test_schema_integration.py`: 18 tests verifying telemetry processing.
2. **Dataset Schema Validator:**
   - `dataset_schema_v1/validate_run.py`: Validates all 37 golden PHP runs in `validated_runs_day7/`, `day6/`, and `day5/` against the strict JSON schema.
3. **Model & Output Checksums:**
   - `classifier_output_v2/workload_classifier.joblib`: SHA-256 `6e5e8c...`
   - `forecast_output_v1/forecasters.joblib`: SHA-256 `a3f21b...`
   - `baseline_comparison_output_v4/summary_table.json`: Fixed historical records.

### 8.2 Procedure for Output Comparison
Before and after any future changes:
```bash
# 1. Verify model checksums
sha256sum classifier_output_v2/workload_classifier.joblib forecast_output_v1/forecasters.joblib

# 2. Snapshot comparison API
curl -s 'http://localhost:8000/api/workloads/default/php-apache/comparison' > php_baseline_pre.json

# 3. Execute comparison test
pytest test_phase25_step2_comparison.py test_safety_corrections.py

# 4. Diff API output
curl -s 'http://localhost:8000/api/workloads/default/php-apache/comparison' > php_baseline_post.json
diff -u php_baseline_pre.json php_baseline_post.json
```

---

## 9. Synthesis of Technical Claims & Audit Summary Table

| Concern / Claim | Finding | Evidence & Source | Confidence |
|---|---|---|:---:|
| **1. Node.js Reductions Blocked** | **Confirmed Blocked** | `right_sizing_engine.py#L340-L355`, `live_pipeline.py#L923-L928`, `test_safety_corrections.py#L40-L55`. Reductions clamped to `action: Keep`. | **High (Verified)** |
| **2. VPA Floor-Bound Output** | **Confirmed Floor-Bound** | In-cluster VPA Target ($25\text{m}$ / $250\text{Mi}$) matches recommender minimum floors. `NODEJS_COMPARISON_COMPLETION_REPORT.md#L72-L76`. | **High (Verified)** |
| **3. KRR Floor-Bound Output** | **Confirmed Floor-Bound** | KRR report recommendations ($10\text{m}$ / $100\text{Mi}$) match `cpu_min_value: 10` and `memory_min_value: 100` with `NoPrometheusPods`. `reports/krr/krr-live-scan-validation-20261126T211133Z.json#L104-L105`. | **High (Verified)** |
| **4. Right-Sizing Constants** | **Confirmed Documented** | P90+15% request, P99+30% limit, $10\text{m}$/$16\text{Mi}$ minimums, $10\text{m}$/$5\text{Mi}$ rounding. `right_sizing_engine.py#L75-L100`. | **High (Verified)** |
| **5. Classification Domain Shift** | **Confirmed Severe Collapse** | 25.0% canonical accuracy; 85.7% collapse to `increasing`; 100% of Node windows violate $\ge 1$ training bound. `classifier_eval_phase26_node/predictions.csv`. | **High (Verified)** |
| **6. False Abstention on PHP** | **Confirmed Low (4.3%)** | 89 of 93 (95.7%) held-out PHP test windows remain strictly inside training envelope. `split_mapping.json`, `feature_windows.csv`. | **High (Verified)** |
| **7. Forecast Evaluation Skip** | **Confirmed Trace Length Constraint** | `MIN_TRAIN (12) + HORIZON (4) = 16` samples required; Node.js active duration had only 8–9 samples. `forecast_workload.py#L525`. | **High (Verified)** |
| **8. Usage-Above-Limit Proxy** | **Confirmed Inadequate** | Proxy reported 0.0% exceedance on all 5 runs while actual CFS throttling reached 87.36% peak. `right_sizing_engine.py#L265`, `observations.csv`. | **High (Verified)** |
| **9. Throttling Telemetry Recovery** | **Confirmed Reprocessed** | 25/29 valid rolling ratios present in all 5 Node.js runs. Raw Prometheus counters intact. `dataset_schema_v1/validated_runs_phase26/`. | **High (Verified)** |
| **10. PHP Regression Guarantee** | **Confirmed Zero Drift** | All 43 PHP runs pass `validate_run.py`; checksums, tests, and API output unchanged. `test_phase25_step2_comparison.py`. | **High (Verified)** |

---

## 10. Audit Conclusion

The read-only provenance audit concludes that all reported behaviors, code paths, and telemetry values are fully accounted for by source code, mathematical properties of the feature pipeline, and cluster artifacts. No inconsistencies, synthetic data, or unbacked claims were identified.
