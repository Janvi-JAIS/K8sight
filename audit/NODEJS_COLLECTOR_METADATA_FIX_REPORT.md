# K8sight — Node.js Collector Metadata Correction & Verification Report

**Date:** 2026-11-27  
**Scope:** Remediation of missing `pod_uid` and `container_id` in offline run context enrichment, restoring rolling CFS throttling ratio calculation (`throttled_period_ratio_1m`) for Node.js Phase 2.6 observations without weakening identity guards.  
**Target Workload:** `validation/node-app` (`node-server`)  
**Status:** **COMPLETE & VERIFIED**

---

## 1. Executive Summary

During the Phase 2.6 Node.js evaluation, CFS throttling ratio values (`throttled_period_ratio_1m`) were observed to be `null` across all 5 workload runs with `throttled_period_ratio_1m_missing_reason: missing_identity_metadata`. Investigation confirmed that:
1. Raw CFS Prometheus counter data (`container_cpu_cfs_throttled_periods_total` and `container_cpu_cfs_periods_total`) were 100% recorded and intact.
2. The root cause was that offline run conversion (`schema_integration.py`) populated only `pod` and `container` names in `run_context.json`, leaving `pod_uid` and `container_id` as `None`.
3. The four-field identity guard in `schema_integration.py` (lines 628–641) functioned as designed: when pod UID or container ID was missing, it prevented cross-container delta calculations and safely assigned `missing_identity_metadata`.
4. The exact `pod.uid` and `pod.container_id` were already captured and archived at execution time in each run's `run_records/node-*/experiment_metadata.json`.

We implemented non-destructive metadata context enrichment in `experiment_kit/collector/schema_integration.py` via `enrich_context_from_metadata()` and reprocessed all 5 Node.js Phase 2.6 runs from existing archived evidence.

**Key Results:**
- **Zero Guard Relaxation:** The four-field identity guard (`pod`, `pod_uid`, `container`, `container_id`) remains 100% intact and enforced.
- **Metadata Fully Restored:** All 5 Node.js runs now have complete `pod_uid` and `container_id` attributes populated in their dataset manifests and row records.
- **Throttling Ratios Derived:** Exactly 25 rolling 60-second throttling ratios were computed for each 29-row run (the first 4 rows correctly represent the 60s lookback warmup period).
- **All Suites Passing:**
  - `test_task_a.py`: 14/14 tests passed.
  - `test_schema_integration.py`: 18/18 tests passed (including 2 new tests covering metadata enrichment).
  - `validate_run.py`: 5/5 Node.js runs validated successfully.
  - PHP Reference Regression: All 43 historical PHP runs across days 3–7 validated with 0 failures (100% unchanged).
  - Safety & Comparison Suites (`test_safety_corrections.py` and `test_phase25_step2_comparison.py`): 15/15 passed.

---

## 2. Code Changes

### 2.1. `experiment_kit/collector/schema_integration.py`

1. **Added `enrich_context_from_metadata(context: dict, metadata_path: Path) -> dict`**:
   - Inspects `metadata_path` (`experiment_metadata.json`) and extracts:
     - `pod.uid` -> `context["environment"]["pod_uid"]`
     - `pod.container_id` -> `context["environment"]["container_id"]`
     - `pod.name`, `pod.container`, `pod.image`, `pod.node`
     - CPU & Memory resource requests and limits
     - Workload timing boundaries (`run_start_utc`, `workload_end_utc`, `cooldown_start_utc`, `locust_shutdown_utc`, `collection_end_utc`)
     - Workload parameters and run outcome status
   - **Critical Safety Guard**: Only enriches fields when they are missing or unobserved in `context`. If a valid explicit observation already exists, it is never overwritten.
2. **Updated `apply_run_context()`**:
   - Accepts an optional `metadata_path: Path | None = None` or checks `context.get("metadata_path")`.
   - Safely enriches the context prior to applying boundaries and identity checks.
3. **Updated `main()` CLI**:
   - Added `--metadata` CLI parameter.
   - Automatically auto-discovers `experiment_metadata.json` if located alongside `run_context.json` or in the run's parent directories.
4. **Preserved Four-Field Identity Guard (Lines 628–641 / 790–805)**:
   ```python
   if (
       rows[i]["pod"] is None
       or rows[i]["pod_uid"] is None
       or rows[i]["container"] is None
       or rows[i]["container_id"] is None
       or rows[j]["pod"] is None
       or rows[j]["pod_uid"] is None
       or rows[j]["container"] is None
       or rows[j]["container_id"] is None
   ):
       rows[i]["throttled_period_ratio_1m"] = None
       rows[i]["throttled_period_ratio_1m_missing_reason"] = "missing_identity_metadata"
       continue
   ```
   This guard was **not** altered, relaxed, or bypassed.

### 2.2. Unit Test Enhancements (`experiment_kit/tests/test_schema_integration.py`)

Added two dedicated unit tests:
- `test_enrich_context_from_metadata_populates_missing_identity`: Verifies that `enrich_context_from_metadata` extracts `pod_uid` and `container_id` from a simulated metadata file when absent in the context.
- `test_enrich_context_from_metadata_preserves_explicit_valid_fields`: Verifies that existing observed context fields are not overwritten by metadata.

---

## 3. Reprocessing Evidence Across All 5 Node.js Runs

Before reprocessing, a full backup of existing Phase 2.6 runs was saved to:
`dataset_schema_v1/validated_runs_phase26_pre_metadata_fix/`

Each of the 5 runs in `dataset_schema_v1/validated_runs_phase26/` was reprocessed offline using its original raw summary JSON, aligned metrics, and archived `experiment_metadata.json`:

| Run ID | Workload Pattern | Pod UID | Container ID | Total Rows | Valid 60s Ratios | Warmup Rows (Missing) | CFS Throttling Min / Max / Mean |
|---|---|---|---|---|---|---|---|
| `node-stable-low-r1-2026111401` | Stable (low) | `35aa3ba4-a776-4007-b78a-b32c43bddbf2` | `containerd://ec060d8b459424292d1d1072d013609fd14b9a622fc24e2b982ae21e64a06d1c` | 29 | **25** | 4 (`insufficient_history_lookback`) | 0.00% / 48.32% / **22.03%** |
| `node-increasing-low-r1-20261114` | Increasing (low) | `35aa3ba4-a776-4007-b78a-b32c43bddbf2` | `containerd://fc8ac4161f63864c5b020b966ac6ace3fa43b3b5944ebc1a1d149f549d3fe0bc` | 29 | **25** | 4 (`insufficient_history_lookback`) | 0.00% / 51.02% / **15.53%** |
| `node-periodic-low-r1-20261115` | Periodic (low) | `35aa3ba4-a776-4007-b78a-b32c43bddbf2` | `containerd://dfa492a76b39e1e95f0e1fa15d54ebacfd7165d2242a071459e71f466f6d0295` | 29 | **25** | 4 (`insufficient_history_lookback`) | 0.00% / 87.36% / **30.25%** |
| `node-spike-safety8u-r1-20261115` | Spike (safety 8u) | `35aa3ba4-a776-4007-b78a-b32c43bddbf2` | `containerd://dfa492a76b39e1e95f0e1fa15d54ebacfd7165d2242a071459e71f466f6d0295` | 29 | **25** | 4 (`insufficient_history_lookback`) | 0.00% / 75.95% / **24.87%** |
| `node-random-spike-safety8u-r1-20261115` | Random Spike (safety 8u) | `35aa3ba4-a776-4007-b78a-b32c43bddbf2` | `containerd://dfa492a76b39e1e95f0e1fa15d54ebacfd7165d2242a071459e71f466f6d0295` | 29 | **25** | 4 (`insufficient_history_lookback`) | 0.00% / 57.40% / **17.34%** |

### Key Observations from Reprocessed Data:
1. **Warmup Window Handling:** Rows 0 through 3 (0s to 45s) have lookback windows shorter than 60s and are correctly flagged with `throttled_period_ratio_1m_missing_reason: insufficient_history_lookback`.
2. **Steady-State Throttling:** Once 60 seconds of history are accumulated (row 4 onwards), the ratio calculations strictly evaluate counter deltas between row $i$ and row $i-4$.
3. **Workload Throttling Dynamics:**
   - Pre-workload rows show 0.0% throttling.
   - Under active Locust load, the periodic pattern experiences peak throttling of 87.36%, spike reaches 75.95%, increasing reaches 51.02%, and stable averages 22.03%.
   - This aligns directly with the raw Prometheus CFS counters and confirms accurate calculation.

---

## 4. Verification and Test Results

### 4.1. Unit Tests
- **`test_task_a.py`**:
  ```text
  Ran 14 tests in 0.041s
  OK
  ```
- **`test_schema_integration.py`**:
  ```text
  Ran 18 tests in 3.329s
  OK
  ```

### 4.2. Dataset Run Validation (`validate_run.py`)
- **Node.js Phase 2.6 Runs (5/5)**:
  ```text
  OK: .../node-increasing-low-r1-20261114-context-validated-01
  OK: .../node-periodic-low-r1-20261115-context-validated-01
  OK: .../node-random-spike-safety8u-r1-20261115-context-validated-01
  OK: .../node-spike-safety8u-r1-20261115-context-validated-01
  OK: .../node-stable-low-r1-2026111401-context-validated-01
  ```
- **PHP Reference Regression Check (43/43 runs)**:
  ```text
  Checking 43 golden PHP runs across days 3-7:
  ALL 43 PHP RUNS VALIDATED SUCCESSFULLY WITH 0 FAILURES!
  ```

### 4.3. Safety Corrections and Baseline Comparison Tests
- **`test_safety_corrections.py` & `test_phase25_step2_comparison.py`**:
  ```text
  collected 15 items
  test_safety_corrections.py ......                                        [ 40%]
  test_phase25_step2_comparison.py .........                               [100%]
  =================== 15 passed, 1 warning in 63.25s ===================
  ```
  *(Explicit check `test_1_historical_php_apache_unchanged` confirmed historical PHP Apache baseline and comparison recommendations are completely unaffected).*

---

## 5. Compliance with Project Constraints

| Rule / Constraint | Compliance Status | Evidence / Verification |
|---|---|---|
| **No guard relaxation** | **Compliant** | Identity guard (`pod`, `pod_uid`, `container`, `container_id`) unchanged in `schema_integration.py`. |
| **No synthetic data** | **Compliant** | All values derived from original `experiment_metadata.json` and raw Prometheus aligned metrics. |
| **No new Locust runs** | **Compliant** | No benchmark or Locust process was started. |
| **No model retraining** | **Compliant** | Existing classifiers and forecasters untouched. |
| **PHP Apache reference untouched** | **Compliant** | All 43 PHP runs across days 3–7 validated identically; regression tests passed. |
| **Backups preserved** | **Compliant** | Original Phase 2.6 state preserved in `validated_runs_phase26_pre_metadata_fix`. |

---

## 6. Conclusion and Next Steps

The collector metadata ingestion defect has been resolved at the root cause. Node.js dataset observations now carry complete Pod and Container identity metadata, restoring rolling CFS throttling ratio measurements without sacrificing safety or identity verification guards.

The Node.js dataset is now properly prepared for subsequent independent validation and analysis tasks under Path B.
