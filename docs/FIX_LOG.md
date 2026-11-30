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
