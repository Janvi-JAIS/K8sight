# K8sight Data Availability and Lineage Audit

## Executive Summary

This document records the exact, verified data availability, lineage, and artifact counts across the repository as evaluated by `tools/check_data_availability.py`. No data or metrics have been fabricated.

---

## 1. V2 Dataset Split (37 Runs)

The V2 classification dataset (`dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/split_mapping.json`) defines 37 runs (348 total feature windows):
- **Train split**: 27 runs, 255 feature windows
- **Locked test split**: 10 runs, 93 feature windows

### Observations Availability
- **37 / 37 runs (100%)** contain valid, non-empty `observations.csv` files.
- Breakdown:
  - Day 4 runs: Located in `dataset_schema_v1/validated_runs_day4/` (4 runs)
  - Day 5 runs: Located in `dataset_schema_v1/validated_runs_day5/` (11 runs, all `context-validated`)
  - Day 7 runs: Located in `dataset_schema_v1/validated_runs_day7/` (22 runs, all `context-validated`)
- Missing `observations.csv`: **0 runs**.

---

## 2. Acceptance Record Store Audit

- **Acceptance record store location**: `dataset_schema_v1/acceptance_records/`
- **Total acceptance record JSON files**: 37 files (one per V2 run).
- **Source artifacts referenced**: Each record explicitly references 4 source artifacts:
  1. `manifest.json` (role: `manifest`)
  2. `observations.csv` (role: `observations`)
  3. `experiment_metadata.json` (role: `experiment_metadata`)
  4. `prometheus_raw/collection_summary.json` (role: `collection_summary`)
- **Total referenced artifacts**: $37 \times 4 = 148$ source artifacts.
- **Artifacts verified present on disk**: **148 / 148 (100%)**.
- **Missing referenced source artifacts**: **0**.

### Clarification of the Audit's "110 Missing Artifacts" Finding
The independent audit reported approximately 110 missing artifacts. Investigation reveals the exact root cause:
- Under `dataset_schema_v1/acceptance_records.py`, an acceptance record evaluated for `throttling_analysis` requires 3 raw CFS metrics:
  - `cfs_throttled_periods_raw` (`container_cpu_cfs_throttled_periods_total.json`)
  - `cfs_periods_raw` (`container_cpu_cfs_periods_total.json`)
  - `cfs_throttled_seconds_raw` (`container_cpu_cfs_throttled_seconds_total.json`)
- Across 37 runs, $37 \times 3 = 111$ raw CFS metric dumps would be required for full throttling acceptance.
- These raw Prometheus query dumps are absent from `run_records/*/prometheus_raw/`.
- Crucially, all 37 acceptance records in `dataset_schema_v1/acceptance_records/` explicitly record:
  ```json
  "throttling_evidence": {
    "observed_status": "unknown",
    "calculation_reviewed": "not_applicable",
    "aligned_counter_coverage": "not_applicable",
    "reset_gap_checks": "not_applicable",
    "interpretation_criteria_reviewed": "not_applicable"
  },
  "decision": {
    "status": "accepted_for_cpu_memory_classification",
    "authorized_scope": "cpu_memory_classification"
  }
  ```
- **Conclusion**: The runs were accepted strictly for `cpu_memory_classification`, NOT `throttling_analysis`. The 110/111 missing files are the uncollected raw CFS time series from historical Locust runs.

---

## 3. Day-5 and Day-7 Run Artifacts

### Day-5 Artifacts
- Total Day-5 runs in V2 split: 11 runs.
- `context-validated` directories present: **11 / 11 (100%)**.
- Schema-validated-only runs: **0**.
- Completely missing runs: **0**.

### Day-7 Artifacts
- Total Day-7 runs in V2 split: 22 runs.
- Present in `dataset_schema_v1/validated_runs_day7/`: **22 / 22 (100%)**.
- Present in `run_records/`: **22 / 22 (100%)**.
- Missing: **0**.

---

## 4. Lineage Gaps & Data Caveats

1. **CFS Counter Raw Data Gap**: The historical training runs (Days 4–7) collected CPU and memory utilization, but did not dump raw CFS quota counters into `prometheus_raw/`.
2. **CPU Demand Censoring**: Because workloads were run under a 500m CPU limit, CPU utilization peaks near 500m represent censored demand, not unconstrained demand.
3. **Node.js Telemetry**: Node.js runs were conducted under Phase 2.6 in namespace `validation`. Node.js remains an integrated, advisory, unvalidated workload.
