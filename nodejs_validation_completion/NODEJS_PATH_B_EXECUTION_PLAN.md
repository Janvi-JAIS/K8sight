# K8sight — Path B: Full Node.js-Specific Validation & Experiment Plan (Revised)

**Document:** `nodejs_validation_completion/NODEJS_PATH_B_EXECUTION_PLAN.md`  
**Status:** REVISED EXECUTION PLAN (Read-Only Planning Phase — Pending Approval)  
**Date:** November 27, 2026  
**Auditor / Architect:** Antigravity (Google DeepMind)  
**Target Workload:** `validation/node-app` (Container: `node-server`, Node.js 24 Alpine)  
**Reference Workload (Frozen):** `default/php-apache` (Container: `hpa-example`)

---

## 1. Executive Summary & Objective

The objective of **Path B** is to establish whether K8sight can produce reliable, empirical, evidence-backed CPU and memory resource recommendations for Node.js workloads, independently of the already validated PHP-Apache reference workload.

### Mandatory Preservation & Safety Rules
1. **PHP-Apache Remains Strictly Frozen:**  
   PHP-Apache is K8sight's validated research baseline. Its models (`classifier_output_v1`, `classifier_output_v2`, `forecast_output_v1`), datasets (`dataset_schema_v1/training_datasets/`), benchmark metrics, and right-sizing outputs are strictly read-only and will never be overwritten or mixed with Node.js data.
2. **Preservation of Existing Node.js Diagnostics:**  
   All Phase 2.6 diagnostic traces, acceptance records, and reports (`NODEJS_VALIDATION_CLOSURE_REPORT.md`, `gap_analysis.md`, `classification_diagnostic.md`, `cfs_throttling_reconciliation.md`, `ood_gate_feasibility.md`, `rightsizing_safety_feasibility.md`) are preserved in full.
3. **Locust as Sole Controlled Generator:**  
   All synthetic workloads must be generated through `experiment_kit` and Locust with reproducible seeds and deterministic parameters.
4. **Epistemic Discipline:**  
   Node.js will **not** be claimed as "validated" until all empirical acceptance criteria defined herein have been demonstrably met. Existing evidence is strictly separated from proposed future work.

---

## 2. Synthesis of Existing Node.js Evidence

Five benchmark runs were executed against `validation/node-app` during Phase 2.6.

```
+----------------------------------------------------------------------------------------------------+
|                                  EXISTING NODE.JS EVIDENCE BASE                                    |
+------------------------------------+-----------+----------+---------------+------------------------+
| Run Identifier                     | Pattern   | Duration | Total Samples | Active Window Samples  |
+------------------------------------+-----------+----------+---------------+------------------------+
| node-stable-low-r1-2026111401      | stable    | 420s     | 29 (15s step) | 8 samples (123s)       |
| node-increasing-low-r1-20261114    | increasing| 420s     | 29 (15s step) | 9 samples (125s)       |
| node-periodic-low-r1-20261115      | periodic  | 420s     | 29 (15s step) | 8 samples (125s)       |
| node-spike-safety8u-r1-20261115    | spike     | 420s     | 29 (15s step) | 9 samples (123s)       |
| node-random-spike-safety8u-r1-2026 | rand_spike| 420s     | 29 (15s step) | 8 samples (122s)       |
+------------------------------------+-----------+----------+---------------+------------------------+
```

### 2.1 Telemetry Quality and Scraper Defect
- **Cadence & Integrity:** 15s sampling via cAdvisor. Verified source integrity, zero duplicate timestamps, zero HTTP dropouts (`locust_failures.csv` = 0.0%).
- **Collector Metadata Gap:** In `experiment_kit/collector/schema_integration.py` (lines 628–635), rolling counter calculations mandate non-null `("pod", "pod_uid", "container", "container_id")`. Because the scraper did not resolve `pod_uid` or parse `container_id` from cgroup paths, `throttled_period_ratio_1m` in `observations.csv` was null, despite raw cumulative counters being completely intact.

### 2.2 Reconciled CFS Throttling & Memory Evidence
- **Severe Linux CFS Throttling [MEASURED RESULT]:**  
  As established in `cfs_throttling_reconciliation.md`, under the 200m limit container `node-server` suffered:
  - `increasing`: **35.83%** of CFS periods throttled ($14.65\text{s}$ throttled CPU time).
  - `stable`: **47.82%** of CFS periods throttled ($12.84\text{s}$ throttled CPU time).
  - `periodic`: **70.27%** of CFS periods throttled ($38.08\text{s}$ throttled CPU time).
  - `spike`: **65.06%** of CFS periods throttled ($25.81\text{s}$ throttled CPU time).
  - `random_spike`: **43.45%** of CFS periods throttled ($10.41\text{s}$ throttled CPU time).
  *Physical Cause:* Under a 200m limit, CFS quota is $20\text{ms}$ per $100\text{ms}$. Synchronous 50ms burner loops instantly exhausted the period quota, causing Linux to freeze execution for the remaining 80ms of each period.
- **Memory Footprint [MEASURED RESULT]:**  
  Memory working set was compact and stable at **16.0 MiB to 32.7 MiB** (well within 64Mi request and 128Mi limit). Zero OOM kills occurred.

### 2.3 ML Classification & Forecasting Limitations
- **Zero-Shot Classifier Failure [MEASURED RESULT]:**  
  Evaluating the frozen PHP-trained Random Forest V2 yielded **25.0% canonical accuracy** (1/4 correct) and **14.3% overall** (1/7 correct). All prediction probabilities were $\le 0.45$.
- **Sample Starvation in Forecaster [MEASURED RESULT]:**  
  Active phases lasted only 120s (8–9 points). `forecast_workload.py` enforces a minimum sequence constraint of $12\text{ (train)} + 4\text{ (horizon)} = 16$ points, preventing offline walk-forward verification.

### 2.4 Right-Sizing Behavior
- Multi-tiered reduction inhibitors safely held `stable` and `increasing` at **`Keep`**. On `periodic` and `spike`, empirical peaks triggered **`Increase`** ($210\text{m}/280\text{m}$ and $190\text{m}/260\text{m}$).
- **Crucial Gap:** Sizing recommendations were simulated offline and **never tested on the cluster**.

---

## 3. Scope Separation: Required vs. Optional vs. Future

To maintain focus and avoid scope creep, Path B activities are strictly categorized into three decoupled tracks:

```
+----------------------------------------------------------------------------------------------------+
|                                    SCOPE CATEGORIZATION MATRIX                                     |
+------------------------------------+--------------------------------+------------------------------+
| Track 1: Required for Node.js      | Track 2: Optional Comparison   | Track 3: Future Generic      |
| Validation (Core Objective)        | Parity Enhancements            | Workload Onboarding          |
+------------------------------------+--------------------------------+------------------------------+
| 1. Collector scraper fix           | 1. Author & deploy Node.js     | 1. Generalize ML pipeline to |
|    (pod_uid/container_id).         |    VPA manifest (vpa.yaml).    |    arbitrary runtimes.       |
| 2. Multi-run Locust campaign       | 2. Install Robusta KRR CLI     | 2. Dynamic auto-tuning of    |
|    (statistical replication).      |    and run live container      |    percentile margins.       |
| 3. Dedicated Node.js classifier &  |    scan on validation ns.      | 3. In-cluster Custom Resource|
|    walk-forward forecaster.        | 3. Populate genuine VPA & KRR  |    Definition (CRD) operator |
| 4. Closed-loop throttling test     |    columns on Comparison page. |    for autonomous mutation.  |
|    proving remediation (< 5%).     |                                |                              |
| 5. Memory stability verification.  |                                |                              |
+------------------------------------+--------------------------------+------------------------------+
```

---

## 4. Pre-Flight Verification of Environment & Tools

Before scheduling experiments or tests, the state of required tools was verified:

```
+------------------------------------+-----------------+---------------------------------------------+
| Component / Tool                   | Status          | Evidence & Operational Note                 |
+------------------------------------+-----------------+---------------------------------------------+
| Prometheus Connectivity            | VERIFIED (Live) | http://localhost:9090 responds Healthy.     |
| Kubernetes Cluster Connectivity    | VERIFIED (Live) | desktop-control-plane connected, pods ready.|
| In-Cluster VPA Recommender Pod     | VERIFIED (Live) | kube-system/k8sight-vpa-recommender running.|
| Node.js Workload (validation/node) | VERIFIED (Live) | Running, serving /health and /cpu-work.     |
| Node.js VPA Manifest (vpa.yaml)    | NOT FOUND       | workloads/node-app/ has no VPA manifest.    |
| Robusta KRR CLI                    | NOT INSTALLED   | Neither python -m krr nor which krr exists. |
+------------------------------------+-----------------+---------------------------------------------+
```

*Operational Consequence:* Track 1 (core validation) requires zero external CLI tools. Track 2 (comparison enhancements) requires authoring `workloads/node-app/vpa.yaml` and installing `robusta-krr` in the local environment.

---

## 5. Experiment Design: Statistical Replication & Run Evaluation

### 5.1 Evaluation of 3-Run Protocol vs. 5-Run Protocol
- **Limitation of 3 Runs (2 Train + 1 Test):**  
  Having only **1 held-out test run per pattern** creates single-point-of-failure risk. If that single test run encounters a container initialization anomaly, node CPU contention, or Prometheus scrape delay, the test metric is permanently distorted. Standard deviations and confidence intervals cannot be computed on $N=1$ test run.
- **Recommended Robust Protocol:** **5 runs per pattern across 5 patterns = 25 runs total**.
  - **Partitioning:** 3 runs for Training (15 runs) + 2 independent held-out runs for Testing (10 runs).
  - **Advantage:** Enables true out-of-sample statistical evaluation, standard error computation, and cross-run variance analysis without single-run fragility.

### 5.2 Proposed 25-Run Experiment Matrix

```
+---------------------------------------------------------------------------------------------------------------------+
|                                    NODE.JS EXPERIMENT CAMPAIGN (25 RUNS TOTAL)                                      |
+---------------+-------+----------------------+--------------------+--------------------+-------------+--------------+
| Pattern       | Runs  | Locust Concurrency   | Target Endpoint    | Active Duration    | Samples/Run | Partition    |
+---------------+-------+----------------------+--------------------+--------------------+-------------+--------------+
| stable        | 5 runs| 10 users, spawn 5    | /cpu-work?dur=0.05 | 300s (5 min)       | 21 active   | 3 Trn, 2 Tst |
| increasing    | 5 runs| 5 -> 60 users ramp   | /cpu-work?dur=0.05 | 600s (10 min)      | 41 active   | 3 Trn, 2 Tst |
| periodic      | 5 runs| 5-40 users, 120s osc | /cpu-work?dur=0.05 | 600s (10 min)      | 41 active   | 3 Trn, 2 Tst |
| spike         | 5 runs| 5 base -> 50u burst  | /cpu-work?dur=0.05 | 360s (6 min)       | 25 active   | 3 Trn, 2 Tst |
| random_spike  | 5 runs| 8 base -> 35u bursts | /cpu-work?dur=0.05 | 600s (10 min)      | 41 active   | 3 Trn, 2 Tst |
+---------------+-------+----------------------+--------------------+--------------------+-------------+--------------+
```

### 5.3 Workload Tuning & Concurrency Guardrails
- Total collection duration per run: Pre-start (120s) + Active (300s–600s) + Cooldown (180s) = 600s–900s (10–15 min).
- Burst concurrency is clamped to 35–50 users (respecting single-threaded event loop capacity while safely driving CPU utilization into the 150m–190m range to induce controlled limit-exceedance proxies).
- Total active samples yielded: **~845 samples across 25 runs** (~650 sliding windows), completely eliminating sample starvation.

---

## 6. Machine Learning & Forecasting Validation

### 6.1 Artifact Isolation & Dedicated Versioned Paths
To ensure zero possibility of overwriting PHP-Apache reference models:
- **Node.js Classifier Directory:** `classifier_output_node_v1/`
  - Model: `classifier_output_node_v1/workload_classifier.joblib`
  - Manifest & Metrics: `classifier_output_node_v1/metrics.json`
- **Node.js Forecaster Directory:** `forecast_output_node_v1/`
  - Model: `forecast_output_node_v1/forecasters.joblib`
  - Metrics: `forecast_output_node_v1/metrics.json`
- **Node.js Sizing Output:** `right_sizing_output_node_v1/`
- **Node.js Dataset Directory:** `dataset_schema_v1/validated_runs_node/`

*Strict Prohibition:* Scripts must fail immediately if configured to write to `classifier_output_v1/`, `classifier_output_v2/`, or `forecast_output_v1/`.

### 6.2 Classification Acceptance Metrics (on Held-Out Test Set)
- **Macro F1-Score:** $\ge 0.80$ across all 5 classes on the 10 held-out test runs.
- **Overall Accuracy:** $\ge 80.0\%$.
- **Window-Vote Agreement:** Majority share $\ge 0.65$ during steady-state active load.
- **Leakage Prevention:** Run-level stratification. No window from a test run is ever present in training data.

### 6.3 CPU Forecasting Evaluation: Relative Acceptance Standards
Arbitrary absolute MAE/RMSE thresholds (e.g. "$\le 15\text{m}$") are rejected because workload variation differs dramatically between stable load ($10\text{m}$) and periodic peaks ($190\text{m}$).

Forecasting acceptance is evaluated against **three rigorous relative criteria**:
1. **Outperformance vs. Naive Persistence Baseline ($y_{t+h} = y_t$):**  
   The forecaster must achieve $\ge 15.0\%$ MAE reduction relative to the naive persistence model across dynamic patterns (`increasing`, `periodic`, `spike`):
   $$\text{Skill Score} = 1 - \frac{\text{MAE}_{\text{model}}}{\text{MAE}_{\text{naive}}} \ge 0.15$$
2. **Normalized MAE Relative to Workload Dynamic Range:**  
   $$\text{NMAE} = \frac{\text{MAE}}{P_{90} - P_{10}} \le 0.20 \quad (\text{Error is } \le 20\% \text{ of active dynamic range})$$
3. **Decision Usefulness (Headroom Protection):**  
   On upward transitions (`increasing` and `spike` onset), $\text{Forecast Max} \ge P_{90}$ in $\ge 80.0\%$ of evaluation windows, directly preventing CFS quota clipping.

---

## 7. Right-Sizing Engine: Formula Preservation & Reduction Gates

### 7.1 Strict Preservation of Existing Right-Sizing Formulas
The existing formulas in `right_sizing_engine.py` (lines 516–526) are preserved without modification. Any alternative formula proposal is formally withdrawn until explicit approval is granted.

```python
# Preserved CPU Formulas (right_sizing_engine.py lines 516-520)
cpu_request_raw = max(cpu_pct["p90"], forecast_mean) * (1 + 0.15)
cpu_request     = max(10, round_up(cpu_request_raw, 10))
cpu_limit_raw   = max(cpu_pct["p99"], forecast_max, cpu_request) * (1 + 0.30)
cpu_limit       = max(cpu_request, round_up(cpu_limit_raw, 10))

# Preserved Memory Formulas (right_sizing_engine.py lines 522-526)
mem_request_raw = mem_pct["p90"] * (1 + 0.15)
mem_request     = max(16, round_up(mem_request_raw, 4))
mem_limit_raw   = max(mem_pct["p99"], mem_pct["max"]) * (1 + 0.30)
mem_limit       = max(mem_request, round_up(mem_limit_raw, 4))
```

### 7.2 Empirical Conditions Required Before Authorizing Resource Reductions
Autonomous resource reduction authority (`Keep` $\rightarrow$ `Reduce`) will **never** be unlocked by classifier confidence or limit-exceedance proxies alone. Authorizing reductions strictly mandates:

```
+----------------------------------------------------------------------------------------------------+
|                                REDUCTION AUTHORIZATION PREREQUISITES                               |
+------------------------------------+---------------------------------------------------------------+
| Gate Dimension                     | Mandatory Empirical Requirement                               |
+------------------------------------+---------------------------------------------------------------+
| 1. Actual CFS Throttling           | Raw cgroup throttled periods delta == 0 during active load.   |
| 2. Actual Memory Pressure          | Working set <= 70% of proposed request; zero page reclaims.   |
| 3. Genuine OOM Evidence            | container_oom_events_total == 0; zero container terminations.  |
| 4. Observation Duration            | Continuous aligned telemetry >= 15 minutes (>= 60 samples).   |
| 5. Workload Pattern Stability      | Pattern is stable, increasing, or periodic (NOT spike/random).|
| 6. Model Agreement                 | Dedicated Node.js classifier window-vote agreement >= 0.65.   |
| 7. Post-Change Verification Window | Applied reduction verified under Locust load for >= 15 min    |
|                                    | with zero throttling or memory pressure recurrence.           |
+------------------------------------+---------------------------------------------------------------+
```

---

## 8. Closed-Loop Throttling Remediation & Rollback Protocol

### 8.1 Controlled Closed-Loop Verification
To prove that K8sight recommendations actually remediate infrastructure risk:
1. **Baseline Measurement:** Measure active CFS throttling under baseline ($100\text{m}/200\text{m}$) using seed-controlled Locust load.
2. **Sizing Derivation:** Run `right_sizing_engine.py` on the training runs to compute recommended request/limit (e.g. $210\text{m}/280\text{m}$).
3. **Controlled Staging:** Sizing changes are **never applied automatically**. The operator stages the recommended spec via an explicit, audited patch script.
4. **Reproducible Load Execution:** Re-run the **exact identical Locust scenario** using the same random seed, concurrency, and duration.
5. **Success Criterion:** Active CFS period throttling drops from **$> 35.0\%$ to $< 5.0\%$** without inducing pod restarts or memory leaks.

### 8.2 Mandatory Rollback Safeguard
Before applying any sizing modification to `validation/node-app`:
1. Capture deployment state: `kubectl get deployment node-app -n validation -o yaml > /tmp/node-app-rollback-manifest.yaml`.
2. Generate automated rollback script: `rollback_node_app.sh`.
3. If container restarts, error rates exceed 0.1%, or memory pressure spikes, the rollback script executes immediately to restore the $100\text{m}/200\text{m}$, $64\text{Mi}/128\text{Mi}$ baseline.

---

## 9. Explicit Pass, Fail, and Inconclusive Outcomes

Criteria will **never be relaxed** to force a positive conclusion:

```
+----------------------------------------------------------------------------------------------------+
|                                    OUTCOME DECISION FRAMEWORK                                      |
+--------------+-------------------------------------------------------------------------------------+
| Outcome      | Precise Empirical Conditions                                                        |
+--------------+-------------------------------------------------------------------------------------+
| PASS         | 1. Dedicated Node.js classifier achieves Macro F1 >= 0.80 on held-out test runs.    |
|              | 2. Forecaster beats naive baseline by >= 15% and NMAE <= 0.20 on active test runs.  |
|              | 3. Closed-loop sizing test proves active CFS throttling drops from > 35% to < 5.0%. |
|              | 4. Zero OOM kills, zero pod restarts, zero memory pressure under right-sized spec.  |
|              | 5. All existing 107 regression tests pass with zero failures.                       |
+--------------+-------------------------------------------------------------------------------------+
| FAIL         | 1. Classifier Macro F1 < 0.70 after parameter tuning.                               |
|              | 2. Forecaster fails to outperform naive persistence baseline.                       |
|              | 3. Applying right-sized limits fails to reduce CFS throttling below 10.0%.          |
|              | 4. Any memory exhaustion (OOM kill) occurs under recommended memory limit.          |
+--------------+-------------------------------------------------------------------------------------+
| INCONCLUSIVE | 1. Background node CPU contention prevents reproducible Locust telemetry.          |
|              | 2. High variance between identical runs prevents stable model training.             |
|              | 3. Telemetry scraper experiences unrecoverable scrape drops or clock drift.         |
|              | *Action:* Report inconclusive finding; do NOT claim workload validation.           |
+--------------+-------------------------------------------------------------------------------------+
```

---

## 10. Realistic Execution Sequence & Effort Estimates

A realistic timeline accounts for cluster cooldowns, container stabilization, Locust ramp-ups, data processing, model tuning, and report generation:

```mermaid
flowchart TD
    P1["Phase 1: Harness & Scraper Fixes (1.5d)"] --> P2["Phase 2: 25-Run Locust Campaign (3.5d)"]
    P2 --> P3["Phase 3: Dataset Ingestion & Minting (1.0d)"]
    P3 --> P4["Phase 4: Node.js ML Model Training (2.0d)"]
    P4 --> P5["Phase 5: Closed-Loop Sizing Test (1.5d)"]
    P5 --> P6["Phase 6: Optional Comparison Parity (1.0d)"]
    P6 --> P7["Phase 7: Final Documentation & Audit (1.5d)"]
```

| Phase | Activities & Operational Steps | Buffer & Cooldown Considerations | Realistic Duration |
| :--- | :--- | :--- | :---: |
| **Phase 1: Harness & Scraper Fixes** | Fix `schema_integration.py` (`pod_uid`, `container_id`). Verify Locust parameterization and cAdvisor counter monotonicity. | Includes local regression test runs. | **1.5 days** |
| **Phase 2: Locust Campaign** | Execute 25 benchmark runs (5 runs $\times$ 5 patterns). Active duration 5–10 min per run. | 5 min stabilization between runs; rerun buffer for 3 potential anomalous runs. | **3.5 days** |
| **Phase 3: Ingestion & Minting** | Ingest runs into `dataset_schema_v1/validated_runs_node/`. Mint `accept-cpu-node-*.json`. Verify zero nulls. | Data integrity auditing and checksum verification. | **1.0 day** |
| **Phase 4: ML Training & Evaluation** | Train dedicated Node.js classifier & Ridge forecaster. Evaluate on 10 held-out test runs vs. naive baseline. | Hyperparameter tuning and feature importance inspection. | **2.0 days** |
| **Phase 5: Closed-Loop Sizing** | Stage right-sized CPU limit ($280\text{m}$) with rollback safeguards. Re-run Locust load; measure throttling reduction. | Mandatory rollback verification step; pre- and post-test cooldowns. | **1.5 days** |
| **Phase 6: Optional Parity** | *Track 2:* Apply `workloads/node-app/vpa.yaml`. Install KRR CLI and execute live scan on `validation` ns. | Non-blocking to core validation; depends on external tools. | **1.0 day** |
| **Phase 7: Documentation & Closure** | Document empirical findings, update matrices, verify frontend/backend, write Final Path B Closure Report. | Thorough peer-review quality documentation. | **1.5 days** |

**Total Estimated Implementation Duration:** **11.0 to 12.0 Engineering Days**

---

## 11. Strict Preservation Checklist

The following paths are designated **STRICTLY READ-ONLY**:

### A. Protected PHP-Apache Reference Foundation
- [x] `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/`
- [x] `dataset_schema_v1/acceptance_records/` (all 37 existing PHP acceptance JSONs)
- [x] `classifier_output_v1/` and `classifier_output_v2/`
- [x] `forecast_output_v1/` and `forecast_output_v2/`
- [x] `right_sizing_output_v1/` and `right_sizing_output_v2/`
- [x] `baseline_comparison_output/` through `baseline_comparison_output_v4/`
- [x] `reports/krr/krr-live-scan-20261027T105759Z.json` and all existing October 2026 reports
- [x] `default/php-apache` Deployment and `default/php-apache-vpa` Kubernetes objects

### B. Protected Phase 2.6 Node.js Diagnostic Traces
- [x] `run_records/node-stable-low-r1-2026111401/`
- [x] `run_records/node-increasing-low-r1-20261114/`
- [x] `run_records/node-periodic-low-r1-20261115/`
- [x] `run_records/node-spike-safety8u-r1-20261115/`
- [x] `run_records/node-random-spike-safety8u-r1-20261115/`
- [x] `dataset_schema_v1/validated_runs_phase26/`
- [x] `nodejs_validation_completion/NODEJS_VALIDATION_CLOSURE_REPORT.md`
- [x] `nodejs_validation_completion/cfs_throttling_reconciliation.md`
- [x] `nodejs_validation_completion/gap_analysis.md`
- [x] `nodejs_validation_completion/classification_diagnostic.md`
- [x] `nodejs_validation_completion/ood_gate_feasibility.md`
- [x] `nodejs_validation_completion/rightsizing_safety_feasibility.md`
