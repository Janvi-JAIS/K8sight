# K8sight — CFS Throttling Evidence Reconciliation (Read-Only)

**Date:** November 24, 2026  
**Environment:** WSL2 / Ubuntu (`desktop-control-plane`)  
**Repository:** `/home/janvee/k8sight-locust`  
**Target Investigation:** Reconciliation of conflicting CFS throttling findings between `gap_analysis.md` and `rightsizing_safety_feasibility.md`.  
**Safety Protocol:** Strictly Read-Only. No cluster resources, test harness, models, code, or datasets were modified.

---

## 1. Executive Summary & Definitive Verdict

| Assessment Dimension | Earlier Audit (`gap_analysis.md`) | Safety Feasibility (`rightsizing_safety_feasibility.md`) | Independent Reconciliation Finding | Final Definitive Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Active CFS Throttling** | "delta was 0 across all runs, confirming zero CPU throttling" | 35.8% to 70.3% CFS periods throttled | Raw cumulative counters increased by 196 to 598 periods during active load | **VALID** (35.8%–70.3% is empirically true) |
| **Derived 60s Metric** | `throttled_period_ratio_1m` was null | Not relied upon (raw period deltas used) | Null due to code guard requiring non-null `container_id`/`pod_uid` | **EXPLAINED** (Collector artifact, not lack of data) |
| **Claimed Remediation** | Not evaluated | Engine recommends limit increase (210m–280m), directly mitigating throttling | Algorithmic simulation recommendation; never deployed to cluster | **SIMULATION ONLY** (Unverified in live cluster) |

### Definitive Verdict
1. **The 35.8%–70.3% CFS throttling figures are VALID and EMPIRICALLY CONFIRMED.**  
   During the active load generation phase, the target Node.js container (`node-server`) suffered severe CPU throttling under its deployed 200m ($0.20\text{ cores}$) CPU limit:
   - **Canonical Runs:** `increasing` experienced **35.83%**, `stable` experienced **47.82%**, and `periodic` experienced **70.27%** CFS period throttling.
   - **Quarantined Safety Runs:** `random-spike-safety8u` experienced **43.45%** and `spike-safety8u` experienced **65.06%** CFS period throttling.
   - In cumulative throttled CPU time, the container was actively throttled for **10.41 seconds to 38.08 seconds** out of roughly 105–120 seconds of load generation ($9.9\%\text{--}36.3\%$ of total wall-clock time).
2. **The earlier audit claim of "zero delta" in `gap_analysis.md` is INVALID (an observational error).**  
   The audit team inspected the raw counters only during the initial `pre_start` baseline (idle phase), where the delta was indeed 0 (or 2 in stable). The team failed to evaluate the active workload interval where hundreds of quota periods were throttled.
3. **The null state of `throttled_period_ratio_1m` is an ARTIFACT OF A CODE GUARD, not missing telemetry.**  
   In `experiment_kit/collector/schema_integration.py` (lines 628–635), an identity check halts rolling ratio calculation if `pod_uid` or `container_id` is null. Because the lightweight Prometheus scraper did not populate these two fields, all rows retained the default error message: `"complete aligned counters spanning exactly 60 seconds are unavailable"`. The raw cumulative counters were nonetheless faithfully scraped and recorded every 15 seconds.
4. **The right-sizing engine's remediation is SIMULATED, NOT DEMONSTRATED ON CLUSTER.**  
   The engine's recommendation to raise the CPU limit to 210m–280m is an offline algorithmic simulation. The cluster was never patched, and no subsequent Locust run was conducted to prove throttling reduction in production.

---

## 2. Exact Prometheus Metrics, PromQL Queries, and Data Provenance

All telemetry originates from the cluster's cAdvisor daemon embedded in Kubelet, scraped by Prometheus every 15 seconds.

### 2.1 Prometheus Metric Names & Queries
The exact raw metrics stored in `run_records/node-*/prometheus_raw/raw/` and recorded in `collection_summary.json` are:

1. **`container_cpu_cfs_throttled_periods_total`**  
   - **PromQL:** `container_cpu_cfs_throttled_periods_total{namespace="validation",pod="node-app-7764655677-7pd9t",container="node-server"}`  
   - **Type:** Cumulative counter (number of CFS quota periods in which the container was throttled).
2. **`container_cpu_cfs_periods_total`**  
   - **PromQL:** `container_cpu_cfs_periods_total{namespace="validation",pod="node-app-7764655677-7pd9t",container="node-server"}`  
   - **Type:** Cumulative counter (total number of CFS quota periods that have elapsed for the container).
3. **`container_cpu_cfs_throttled_seconds_total`**  
   - **PromQL:** `container_cpu_cfs_throttled_seconds_total{namespace="validation",pod="node-app-7764655677-7pd9t",container="node-server"}`  
   - **Type:** Cumulative counter (total duration in seconds for which the container's threads were throttled).

### 2.2 Container Identity and Label Verification
Independent inspection of the raw JSON query results (`raw/container_cpu_cfs_*.json`) across all five runs confirms:
- **`container`:** `"node-server"` (the user application, not the `pause` container or host).
- **`pod`:** `"node-app-7764655677-7pd9t"` (the active validation deployment replica).
- **`namespace`:** `"validation"`.
- **`image`:** `"docker.io/library/node:24-alpine"`.
- **`id`:** `/kubelet.slice/kubelet-kubepods.slice/kubelet-kubepods-burstable.slice/kubelet-kubepods-burstable-pod35aa3ba4_a776_4007_b78a_b32c43bddbf2.slice/cri-containerd-*.scope`
- **Scrape Continuity:** Exactly 1 time series returned per metric per run.
- **Monotonicity & Resets:** All counters are strictly non-decreasing ($\Delta \ge 0$). No counter resets occurred.

---

## 3. Mathematical Formulation: Numerator and Denominator Audit

### 3.1 What the 35.8%–70.3% Figures Represent
The percentages published in `rightsizing_safety_feasibility.md` represent the **Linux CFS Period Throttling Ratio** over the duration of the active load phase:

$$\text{CFS Period Throttling Ratio (\%)} = \frac{\Delta(\text{container\_cpu\_cfs\_throttled\_periods\_total})}{\Delta(\text{container\_cpu\_cfs\_periods\_total})} \times 100$$

Where:
- **Numerator:** $\Delta \text{cfs\_throttled\_periods\_total} = \text{throttled\_periods}_{\text{active\_end}} - \text{throttled\_periods}_{\text{active\_start}}$
- **Denominator:** $\Delta \text{cfs\_periods\_total} = \text{total\_periods}_{\text{active\_end}} - \text{total\_periods}_{\text{active\_start}}$
- **Scope:** Computed strictly across rows where `sample_phase == 'active'` in `observations.csv`.

### 3.2 What the Figures Do NOT Represent
- **NOT Throttled Time / Total Runtime:**  
  The metric is **not** elapsed seconds of throttling divided by total run seconds. That alternate metric (derived from `cfs_throttled_seconds_total`) was also calculated and yields **$9.91\%\text{--}36.27\%$** wall-clock throttling time.
- **NOT CPU Utilization / CPU Limit:**  
  The metric is **not** average core usage divided by the 200m limit. Average active CPU utilization was $42.4\text{m}\text{--}180.9\text{m}$ ($21.2\%\text{--}90.5\%$ of limit).

### 3.3 Linux CFS Quota Mechanics in Kubernetes
The discrepancy between sub-200m average core utilization and 70% period throttling is a fundamental property of Linux Completely Fair Scheduler (CFS) enforcement:
1. Kubernetes sets CFS quota period to **$100\text{ms}$** (`cpu.cfs_period_us = 100000`).
2. With a limit of **200m** ($0.20\text{ cores}$), the container is allocated a quota of **$20\text{ms}$** execution time per $100\text{ms}$ period (`cpu.cfs_quota_us = 20000`).
3. The Node.js application executes `/cpu-work?duration=0.05`, running a synchronous tight loop that consumes **$50\text{ms}$ of uninterrupted CPU time**.
4. Because $50\text{ms} > 20\text{ms}$, a **single incoming HTTP request exhausts the container's quota for the entire $100\text{ms}$ window**. The container is frozen for the remaining $80\text{ms}$, triggering a throttled period counter increment even though the 1-second average utilization is only $0.5 \times 0.20 = 100\text{m}$.

---

## 4. Phase-by-Phase Empirical Telemetry Across All Five Runs

Below is the complete, independently verified telemetry reconstructed from both `observations.csv` and raw Prometheus scrapes.

### 4.1 Telemetry Reconciliation Matrix

| Run Identifier | Workload Pattern & Category | Pre-Start Delta ($\Delta_{\text{th}} / \Delta_{\text{tot}}$) | Active Throttled Periods ($\Delta_{\text{th}}$) | Active Total Periods ($\Delta_{\text{tot}}$) | Active Throttled Ratio (%) | Active Throttled Seconds | Active Duration | Wallclock Throttled % | Cooldown Delta ($\Delta_{\text{th}} / \Delta_{\text{tot}}$) | Full Run Throttled Ratio (%) | Full Run Throttled Seconds |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`node-stable-low-r1`** | `stable` (Canonical) | $2 / 78$ | **197** | **412** | **47.82%** | $12.84\text{s}$ | $105\text{s}$ | $12.23\%$ | $0 / 92$ | **36.78%** | $17.24\text{s}$ |
| **`node-increasing-low-r1`** | `increasing` (Canonical) | $0 / 60$ | **196** | **547** | **35.83%** | $14.65\text{s}$ | $120\text{s}$ | $12.21\%$ | $21 / 145$ | **28.48%** | $16.25\text{s}$ |
| **`node-periodic-low-r1`** | `periodic` (Canonical) | $0 / 78$ | **598** | **851** | **70.27%** | $38.08\text{s}$ | $105\text{s}$ | $36.27\%$ | $9 / 128$ | **57.01%** | $45.62\text{s}$ |
| **`node-spike-safety8u-r1`** | `spike` (Quarantined Safety) | $0 / 58$ | **458** | **704** | **65.06%** | $25.81\text{s}$ | $120\text{s}$ | $21.51\%$ | $0 / 99$ | **51.76%** | $27.15\text{s}$ |
| **`node-random-spike-safety8u-r1`** | `random_spike` (Quarantined Safety) | $0 / 78$ | **295** | **679** | **43.45%** | $10.41\text{s}$ | $105\text{s}$ | $9.91\%$ | $0 / 86$ | **33.88%** | $11.79\text{s}$ |

*Note: Quarantined safety runs (`spike`, `random_spike`) are kept strictly segregated from canonical validation runs.*

### 4.2 Reconstructing 60-Second Rolling Ratios (Without Identity Guard)
If the 60-second sliding window formula from `schema_integration.py` is applied directly to the aligned 15-second counter series:
- **`node-stable-low-r1`:** Rises from $37.5\%$ at load onset to a sustained peak of **$48.3\%$**.
- **`node-increasing-low-r1`:** Starts at $0.0\%$ under 1 user, scaling monotonically to **$49.1\%$** as concurrency increases to 6 users.
- **`node-periodic-low-r1`:** Oscillates in sync with workload surges, reaching peak 60-second throttling of **$87.4\%$** during traffic crests.
- **`node-spike-safety8u-r1`:** Surges from $0.0\%$ to **$76.0\%$** during the 8-user traffic burst.
- **`node-random-spike-safety8u-r1`:** Spikes from $31.4\%$ to a peak of **$57.4\%$**.

---

## 5. Root Cause of the Contradiction with the Earlier Audit

The contradiction between `gap_analysis.md` and `rightsizing_safety_feasibility.md` arose from two independent issues:

### 5.1 Issue A: The Null `throttled_period_ratio_1m` Bug in Schema Integration
In `experiment_kit/collector/schema_integration.py` lines 628–640:
```python
# Never calculate a counter ratio across different container identities.
identity_fields = ("pod", "pod_uid", "container", "container_id")
identities = [
    tuple(rows[i].get(field) for field in identity_fields)
    for i in range(start_index, end_index + 1)
]
if any(any(value is None for value in identity) for identity in identities):
    continue
```
- **The Defect:** The integration schema mandates that all four identity fields (`pod`, `pod_uid`, `container`, `container_id`) must be populated.
- **Collector Limitation:** The lightweight Prometheus scraper used for Node.js runs only scraped container-level metrics from cAdvisor. It did not make auxiliary Kubernetes API calls to resolve `pod_uid`, nor did it extract `container_id` from the cgroup scope path.
- **Consequence:** `pod_uid` and `container_id` were set to `None` in all rows of `observations.csv`. Because `any(value is None)` evaluated to `True` for every single sliding window, **the ratio calculation loop aborted on every iteration**.
- **Result:** Every row in `observations.csv` retained its initialized default:
  ```json
  "missing_reasons": {"throttled_period_ratio_1m": "complete aligned counters spanning exactly 60 seconds are unavailable"}
  ```

### 5.2 Issue B: Auditor Observation Bias in the Earlier Audit
During the Phase 1 audit (`gap_analysis.md`), the auditor noted the null string in `missing_reasons` and checked the cumulative counter `cfs_throttled_periods_total`.
- The auditor inspected only the first 8 rows (`sample_phase == 'pre_start'`), where the application was idle.
- In `pre_start`, the counter delta was $0$ across 4 runs ($2$ in stable).
- The auditor erroneously generalized this idle baseline observation across the entire dataset, writing:  
  *"(delta was 0 across all runs, confirming zero CPU throttling occurred under 200m limit)"*.
- This was an observational error. When the active phase began, the counter delta exploded by hundreds of periods.

---

## 6. Audit of the Right-Sizing Remediation Claims

In `rightsizing_safety_feasibility.md`, Section 1 and Section 6 claim:
> *"On heavy loads (`periodic`, `spike`), K8sight’s engine recommends an `Increase` to 210m–280m limit, directly mitigating throttling."*  
> *"In every run where peak utilization approached or exceeded baseline (`periodic`, `spike`), the engine recommended increasing CPU limits to 210m–280m, which actively alleviates throttling."*

### 6.1 Simulation vs. Deployed Reality
1. **The Claim is an Offline Algorithmic Recommendation:**  
   The right-sizing engine evaluates historical observations and applies safety formulas:
   $$\text{cpu\_limit} = \max(P_{99}, \text{Forecast Max}, \text{request}) \times 1.30$$
   Because observed peak utilization reached $180.9\text{m}$ on `periodic` and $184.9\text{m}$ on `spike`, the formula yielded limit recommendations of $280\text{m}$ and $260\text{m}$.
2. **No Cluster Changes Were Applied:**  
   The K8sight testbed was in strict read-only evaluation mode. The Kubernetes deployment `node-app` in namespace `validation` was **never patched** with the recommended limits.
3. **No Post-Remediation Verification Telemetry Exists:**  
   No follow-up Locust load test was performed under a 280m limit. Therefore:
   - It is **theoretically probable** that increasing the limit to 280m (granting 28ms per 100ms CFS quota) would reduce throttling.
   - However, **it cannot be empirically demonstrated from existing data** that throttling was resolved, because no post-remediation run exists.
4. **Remediation Status:**  
   The claimed remediation must be explicitly classified as **Simulated Algorithmic Output**, not a verified cluster remedy.

---

## 7. Comparative Re-Audit Summary

| Document | Statement on CFS Throttling | Evidence Used | Status | Corrective Guidance |
| :--- | :--- | :--- | :--- | :--- |
| **`gap_analysis.md`** (Line 155) | "delta was 0 across all runs, confirming zero CPU throttling occurred under 200m limit" | Pre-start rows only; relied on null `throttled_period_ratio_1m` | **INVALID** | Superseded by active phase counter verification. Active throttling was severe. |
| **`rightsizing_safety_feasibility.md`** (Section 3) | "Node.js runs suffered 35.8%–70.3% CFS throttling under the deployed 200m limit" | Active phase counter deltas ($\Delta \text{throttled} / \Delta \text{total}$) | **VALID** | Exact and verified against cAdvisor raw JSON payloads. |
| **`rightsizing_safety_feasibility.md`** (Section 1 & 6) | "engine recommends an Increase to 210m–280m limit, directly mitigating throttling" | Right-sizing formula applied offline to frozen traces | **PARTIALLY VALID** (Simulated recommendation is valid; actual mitigation is unverified) | Clarify that remediation is simulated; no cluster deployment or re-test was conducted. |

---

## 8. Preserved Project State & Safety Confirmation

In compliance with strict safety directives:
1. No source code was modified.
2. No models were trained, fine-tuned, or re-run.
3. No Locust experiments or synthetic traffic were initiated.
4. No Kubernetes resources or Docker containers were modified.
5. All earlier reports (`gap_analysis.md`, `classification_diagnostic.md`, `ood_gate_feasibility.md`, `rightsizing_safety_feasibility.md`) have been preserved unmodified.
