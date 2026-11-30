# K8sight Fix and Verification Log

## Global Working Rules Adherence
- Branch: `audit-fixes` (created locally from `3565b95`)
- GitHub push: Strictly disabled.
- Advisory-only behavior strictly preserved.
- Existing output artifacts preserved.

---

## Phase 1: Portability and Reproducibility

### Implemented & Verified Changes
1. **Hardcoded Paths Removed**:
   - `dataset_schema_v1/tests/test_baseline_comparison.py`: Removed `/home/janvee/k8sight-locust`, derived project root dynamically with `K8SIGHT_DATA_DIR` env override support.
   - `ui/backend/config.py`: Removed `~/k8sight-locust` fallback default; root derived dynamically from file location with `K8SIGHT_DATA_DIR` override.
2. **Dependency Setup**:
   - Root `requirements.txt`: Created with verified pinned environment packages (`fastapi==0.162.0`, `scikit-learn==1.9.1`, `pandas==3.0.5`, `numpy==2.5.2`, `pytest==9.1.1`, etc.).
   - `ui/backend/requirements.txt`: Created for backend service.
   - `Makefile`: Created with `setup`, `test`, and `reproduce-classifier` targets.
3. **Pytest Improvements**:
   - `test_phase24.py`: Converted from monolithic script into discrete pytest test functions, marked with `@pytest.mark.integration`.
   - `test_mixed_replica_withholding.py`: Converted into standard pytest test function `test_mixed_replica_telemetry_withholding()`.
   - Configured `pytest.ini` with `addopts = -m "not integration"`. Default test suite runs unit tests without hanging on network/live endpoints.
   - Integration tests (`test_phase24.py`, `test_phase25_backend.py`, `test_phase25_step2_comparison.py`, `test_phase25_step3_frontend.py`, `test_krr_freshness_provenance.py`) marked with `@pytest.mark.integration`.
4. **Continuous Integration**:
   - `.github/workflows/ci.yml`: Created for unit tests on push/PR, no live cluster commands.
5. **Data Availability & Lineage Checker**:
   - Created `tools/check_data_availability.py`.
   - Generated `docs/DATA_LINEAGE.md`.
   - Verified 37/37 V2 runs have `observations.csv` (100%).
   - Verified 37/37 acceptance records exist; 148/148 referenced source artifacts are present on disk.
   - Clarified audit's "110 missing artifacts" finding: 111 raw CFS Prometheus query files were not collected during historical Locust runs because acceptance scope was `cpu_memory_classification`, not `throttling_analysis`.
6. **Classifier Reproduction**:
   - Created `train_classifier_v2.py` specifying the exact 5-fold `StratifiedGroupKFold` model search. Full grid search deferred to prioritize scientific throttling and memory safety fixes.

### Test Results (Phase 1 Baseline)
- Command: `pytest`
- Total collected: 418 items
- Deselected (integration): 37 items
- Passed: 381 passed
- Failed: 0
- Execution time: 142.01s

---

## Phase 2: Linux CFS Quota Throttling and CPU Censoring Corrections

### Implemented & Verified Changes
1. **Linux CFS Quota Censoring Analysis (`analyze_cfs_censoring.py`)**:
   - Analyzed 60 validated runs; evaluated 55 valid PHP-Apache benchmark runs across active stress phases.
   - Verified actual Linux CFS throttling telemetry from `container_cpu_cfs_throttled_periods_total` and `container_cpu_cfs_periods_total`:
     - **Min throttled ratio**: 54.95%
     - **Max throttled ratio**: 96.54%
     - **Mean throttled ratio**: 83.24%
     - **Median throttled ratio**: 84.06%
     - **Fraction of censored runs**: 55 / 55 (100.0%)
   - Output artifacts saved to `cfs_censoring_analysis_v1/`:
     - `cfs_censoring_summary.csv`
     - `cfs_censoring_report.json`
     - `README.md`
2. **Right-Sizing Engine Censoring Awareness (`right_sizing_engine.py`)**:
   - Replaced offline throttling proxy (`cpu > limit`) with CFS-counter throttled-period ratio (`delta_throttled / delta_total`).
   - Exposed CPU censoring indicators:
     - `frac_samples_near_limit_10pct`: fraction of observations within 10% of CPU limit ceiling.
     - `cfs_throttled_period_ratio`: from container CFS metrics.
     - `is_potentially_censored`: flagged if `cfs_throttled_period_ratio > 0.05` or `frac_near_limit_10pct > 0.10`.
     - `cpu_estimate_type`: set to `"LOWER_BOUND"` if `is_potentially_censored` is true, else `"UNCONSTRAINED"`.
     - `deprecated_cpu_over_limit_fraction`: preserved for backwards compatibility and diagnostic logging.
   - Eliminated comparison contradiction in `compare_to_static`:
     - Verdict is now derived directly from evaluation action and censoring state.
     - Static baseline is never labeled "roughly adequate" when recommendations require an increase (e.g. +240% CPU). Labeled as `"static under-provisioned (increase required)"` or `"static baseline potentially constrained (CFS throttling observed; lower bound estimate)"`.
3. **Artifact Regeneration**:
   - Regenerated `right_sizing_output_v3/` using updated censoring-aware engine (`recommendations.json`, `recommendations.csv`, `run_recommendations.csv`, `comparison.csv`, `run_comparison.csv`, `metrics.json`, `README.md`, `run_manifest.json`).
   - Regenerated `baseline_comparison_output_v5/` using `compare_right_sizing_baselines.py` (`baseline_comparison.csv`, `baseline_comparison.json`, `run_level_comparison.csv`, `per_pattern_summary.csv`, `metrics.json`, `README.md`, `run_manifest.json`).
   - Previous versions (`right_sizing_output_v2/` and `baseline_comparison_output_v4/`) strictly retained.
4. **Uncensored Collection Plan**:
   - Documented `tools/uncensored_collection_plan.md` providing step-by-step procedures for raising the CPU limit ceiling to 2000m to observe unconstrained workload demand.
   - Created `experiment_kit/uncensored_experiment_config.json` as a reusable configuration template for future uncensored benchmark runs.

### Test Results (Phase 2 Verification)
- Targeted test suite: `pytest dataset_schema_v1/tests/test_right_sizing_policy.py test_phase2_cfs_safety.py`
- Passed: 54 / 54 passed (0 failures)

---

## Phase 3: Memory Safety Headroom Floor and Fail-Closed Reduction Gates

### Implemented & Verified Changes
1. **Memory Headroom Floor & Floor Enforcement (`right_sizing_engine.py`)**:
   - Implemented `MEM_HEADROOM_MARGIN = 0.50` enforcing that recommended memory limit is at least $1.5\times$ observed maximum memory.
   - Enforced that recommended memory limit must never be below the maximum window-mean observed across patterns for that workload (`PHP_APACHE_MAX_WINDOW_MEAN_MIB = 40.0` or configurable `max_observed_window_mean_mib`).
   - For PHP-Apache, the unsafe 25 MiB memory limit is strictly rejected; limit is sized to at least 40 MiB (exceeding peak window means of 30–40 MiB).
2. **Minimum Observation Window**:
   - Enforced `MIN_SAMPLES_FOR_MEM_REDUCE = 20` (5 minutes of telemetry at 15s sampling cadence).
   - Any trace with $< 20$ samples has memory reduction blocked and held at Keep.
3. **Fail-Closed OOM and Container Restart Gates**:
   - Added `oom_telemetry` inspection for `last_terminated_reason` and container restart counts (`restart_count` / `kube_pod_container_status_restarts_total`).
   - Unclean terminations (e.g. `OOMKilled`, `Error`) strictly block memory reduction.
   - Any positive container restart count ($> 0$) strictly blocks memory reduction.
   - Missing or invalid telemetry under `require_oom_for_reduction=True` fails closed and blocks memory reduction.
4. **Unit Tests (`tests/test_phase3_memory_safety.py`)**:
   - Verified 25 MiB limit is rejected when window means reach 30–40 MiB.
   - Verified custom window-mean floor enforcement.
   - Verified 1.5x headroom floor scaling with observed peak memory.
   - Verified observation window gate (< 20 samples blocks reduction; >= 20 samples permits reduction).
   - Verified fail-closed gate when OOM telemetry is missing or marked unavailable.
   - Verified unclean terminations (`OOMKilled`, `Error`) block memory reduction.
   - Verified container restart counts block memory reduction.
   - Verified clean OOM telemetry with zero restarts permits memory reduction on validated stable workloads.

### Test Results (Phase 3 Verification)
- Full unit test suite: `pytest -q`
- Passed: 391 passed, 37 deselected (integration), 41 subtests passed (0 failures)
- Execution time: 134.63s


