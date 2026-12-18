# K8sight — Closed-Loop Node.js Validation Test Protocol

**Document Version:** 1.1.0 (Post-Review Revision)  
**Date:** 2026-11-27  
**Status:** Protocol Specification Only (Pending User Approval)  
**Target Workload:** `validation/node-app` (`node-server` container)  
**Execution State:** Strictly Non-Executing (Zero code, manifest, or cluster modifications)  

---

## Explicit Scope and Boundary Commitments

* **Single-Variable Intervention:** The first experiment changes **ONLY the CPU limit** (from `200m` to `280m`).
* **Zero Request / Memory Alterations:** CPU request remains strictly `100m`. Memory request remains strictly `64Mi`, and memory limit remains strictly `128Mi`.
* **Pattern Specificity:** Results of this experiment are strictly specific to the canonical periodic workload (`/cpu-work?duration=0.05` under 2 to 10 users).
* **No Premature Generalization:** A successful result does **not** automatically validate `280m` for all workload patterns (e.g. spike, increasing, stable), nor does it establish general Node.js workload safety.
* **PHP Reference Protection:** The PHP-Apache reference workload (`default/php-apache`) and its historical acceptance records remain completely untouched and unreferenced during execution.

---

## 1. Objective and Hypotheses

### 1.1 Objective
To evaluate, under controlled and reproducible conditions, whether increasing the CPU limit of the Node.js validation workload (`validation/node-app`) from the historical baseline limit of `200m` to `280m` (while holding CPU request and memory allocations constant) reduces Linux kernel Completely Fair Scheduler (CFS) throttling and improves client-side latency under the identical canonical periodic Locust load profile.

### 1.2 Hypotheses
* **Primary Hypothesis ($H_1$):** Expanding the container CFS quota ceiling from $20\text{ms}/100\text{ms}$ (`200m`) to $28\text{ms}/100\text{ms}$ (`280m`) grants 40% additional intra-second CPU execution time, measurably reducing the active-region `throttled_period_ratio_1m` and decreasing client response latency relative to the historical baseline.
* **Competing / Null Hypothesis ($H_0$):** Because Node.js processes incoming requests synchronously on a single event loop and `/cpu-work?duration=0.05` requires 50ms of continuous computation, a single request exhausts even a 28ms quota slice. Multi-period throttling and head-of-line queuing delays will persist under concurrency $\ge 6$ users, demonstrating that quota expansion alone is insufficient without multi-worker scaling or higher limits.

---

## 2. Historical Baseline & Resolved Latency Provenance

### 2.1 Baseline Workload & Environment Specification
All baseline parameters are derived directly from archived run record `run_records/node-periodic-low-r1-20261115/experiment_metadata.json` and observation dataset `dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115/observations.csv`:

* **Namespace:** `validation`
* **Deployment:** `node-app`
* **Pod Name (Historical):** `node-app-7764655677-7pd9t`
* **Container:** `node-server`
* **Image:** `docker.io/library/node:24-alpine`
* **Application Entrypoint:** `workloads/node-app/server.js`
* **Replica Count:** Exactly 1
* **Enforced Baseline Resources:**
  * CPU Request: `100m`
  * CPU Limit: `200m` (`cfs_quota_us = 20000`, `cfs_period_us = 100000`)
  * Memory Request: `64Mi`
  * Memory Limit: `128Mi`
* **Pod Restart Count:** 12 at run start (0 restarts during active execution)
* **Cluster Node:** `desktop-control-plane` (single-node Kind cluster)

### 2.2 Locust Workload Profile & Active Boundaries
* **Generator Script:** `experiment_kit/generators/locustfile.py` (SHA256: `e7be002481e330ab5e4fe147feb01477f7d054b8ba3507b85a6337cad7a7b3e5`)
* **Workload Pattern:** `periodic` (low)
* **Target Endpoint:** `http://127.0.0.1:18080/cpu-work?duration=0.05` (50ms synchronous math loop)
* **Concurrency:** Min 2 users, Max 10 users (reached 9 concurrent users in historical run), Period 120s, Spawn Rate 10 users/s
* **Time Boundaries & Verified Execution Timeline (from `experiment_metadata.json` and `locust.log`):**
  * **17:03:31Z – 17:05:31Z (120s):** Pre-start baseline collection (quiescent idle pod, 8 samples: $t_0$–$t_7$).
  * **17:05:32Z:** Launcher spawns Locust subprocess (`run_start_epoch = 1794762332`).
  * **17:05:32Z – 17:05:37Z (5s):** Subprocess startup latency (Locust imports dependencies, initializes gevent runner, and prepares LoadShape; no HTTP traffic sent).
  * **17:05:37Z:** Locust Shape test starts (`1794762337`, logged as `Shape test starting`).
  * **17:05:37Z – 17:07:37Z (120s):** Actual 120-second periodic workload generation. Traffic generation continued through 17:07:32Z (4 users, 3.2 RPS) and the final requests (completing request #655 at 4.1 RPS) were recorded immediately before Locust shutdown.
  * **17:07:37Z:** Shape expires after exactly 120 seconds of load generation (`1794762457`); Locust logs `Shape test stopping` and shuts down cleanly (exit code 0).
  * **17:07:37Z – 17:10:37Z (180s):** Cooldown observation phase (`cooldown_start_epoch = 1794762457`, 12 post-load samples: $t_{17}$–$t_{28}$).
  * **Timeline Arithmetic & Phase Reconciliation:**
    * **Configured Nominal Phase Durations:** Baseline 120s + Workload 120s + Cooldown 180s = **420 seconds (7.0 minutes)** nominal duration sum.
    * **Measured Wall-Clock Elapsed Time (from `experiment_metadata.json`):**
      * Baseline Start: `1794762211` (`17:03:31Z`) $\rightarrow$ Baseline End: `1794762331` (`17:05:31Z`) = **120 seconds**.
      * Launcher Orchestration Gap: `1794762331` to `1794762332` (`17:05:32Z`) = **1 second**.
      * Locust Subprocess Startup: `1794762332` to `1794762337` (`17:05:37Z`) = **5 seconds** (initialization latency before load generation).
      * Locust Load Generation: `1794762337` to `1794762457` (`17:07:37Z`) = **120 seconds** (full 120s shape execution).
      * Cooldown Phase: `1794762457` (`17:07:37Z`) to `1794762637` (`17:10:37Z`) = **180 seconds** (`cooldown_end_epoch`).
      * **Total Elapsed to Cooldown End:** `1794762637 - 1794762211` = **426 seconds (7 minutes, 6 seconds)**.
      * **Total Elapsed to Collector Exit:** `1794762638` (`17:10:38Z`, `collector_finished_epoch`) = **427 seconds (7 minutes, 7 seconds)**.
      * *Arithmetic Reconciliation:* The 6-second excess of measured wall-clock time (426s) over nominal configured duration (420s) is strictly accounted for by 1s launcher transition latency plus 5s Locust subprocess startup latency before shape execution began.
    * **Prometheus Metric Observation Span (29 Aligned Samples & Phase Classification):**
      * Query range: `start_utc = 17:03:31Z` (`1794762211`) to `end_utc = 17:10:38Z` (`1794762638`), step = 15s.
      * The Prometheus scraper returned exactly **29 discrete sample points** (`sample_counts = 29`), spanning from sample 0 ($t_0$) at `17:03:31Z` (`1794762211`) to sample 28 ($t_{28}$) at `17:10:31Z` (`1794762631`).
      * *Fencepost Interval Arithmetic:* 29 samples at 15-second intervals span $29 - 1 = 28$ intervals $\times 15\text{s} = \mathbf{420\text{ seconds}}$ ($7.0\text{ minutes}$) of observation span. Duration must not be inferred as $29 \times 15 = 435\text{s}$ (a fencepost error).
      * *Non-Alignment of Prometheus Grid with Locust Phase Boundaries:* Because Prometheus evaluates at a rigid 15-second sampling grid starting at `17:03:31Z`, the metric scrape timestamps do not align synchronously with the dynamic Locust subprocess execution boundaries (17:05:32Z launcher spawn, 17:05:37Z shape test start, 17:07:37Z shape expiration). Consequently, the 29 discrete samples are rigorously classified as:
        * **Baseline Phase ($t_0$–$t_7$, 8 samples):** `17:03:31Z`–`17:05:16Z` (quiescent pre-workload idle baseline).
        * **Pre-Load Transition ($t_8$, 1 sample):** `17:05:31Z` (captured 1s prior to launcher spawn `17:05:32Z` and 6s prior to actual HTTP traffic start `17:05:37Z`; this sample represents quiescent idle state and must not be described as an active workload sample).
        * **Actual Workload Phase ($t_9$–$t_{16}$, 8 samples):** `17:05:46Z`–`17:07:31Z` (captured while Locust LoadShape was actively generating traffic between `17:05:37Z` and `17:07:37Z`; sample $t_{16}$ at `17:07:31Z` was captured 6 seconds prior to shape expiration while traffic was still generating at 4.1 RPS, and must not be described as a cooldown sample).
        * **Post-Load / Cooldown Phase ($t_{17}$–$t_{28}$, 12 samples):** `17:07:46Z`–`17:10:31Z` (captured post-shutdown after Locust completed shape execution at `17:07:37Z` and exited). The sample grid terminates at `17:10:31Z`, 6 seconds before actual process cooldown conclusion (`17:10:37Z`).

### 2.3 Resolution of Historical Latency Provenance
The technical review noted that earlier E0b summaries and subsequent tables cited seemingly different latency numbers for `node-periodic`. Inspection of the raw source files and Locust source code resolves this distinction completely:

| Metric Dimension | Cumulative Run-Level Aggregated Summary | 10-Second Rolling-Window Snapshot at Wave Crest | Source File & Provenance |
| :--- | :---: | :---: | :--- |
| **Statistical Scope** | Aggregated across all 655 requests over the entire run | 10-second rolling window during the initial ramp-up burst | **Scope Distinction** |
| **File Origin** | `locust_stats.csv` (Row: `Aggregated`) | `locust_stats_history.csv` (Row: `Timestamp=1794762342`) | Raw archived telemetry |
| **Active Users** | Averaged across wave cycles (2 to 9 users) | 6 users (wave crest onset at $N=21$ completed requests) | Locust client state |
| **Median Latency** | **110 ms** (Cumulative Median) | **900 ms** (Rolling 50%) / **830 ms** (Cumulative Total Median) | Reconciled measurements |
| **95th Percentile (P95)** | **290 ms** | **4,300 ms** (Rolling 10s Window) | Reconciled measurement |
| **99th Percentile (P99)** | **1,300 ms** | **4,300 ms** (Rolling 10s Window) | Reconciled measurement |
| **Maximum Response Time** | **4,298.74 ms** | **4,298.74 ms** (Recorded at snapshot `17:05:42Z`)* | Max recorded request |
| **Throughput / Request Count** | 655 total requests ($5.44\text{ RPS}$) | $2.33\text{ RPS}$ (instantaneous) / 21 cumulative requests | Locust client counters |
| **HTTP Request Failures** | 0 ($0.00\%$) | 0 ($0.00\%$) | Client-side status checks |

*\*Note: 4,298.74 ms is the maximum response time recorded by the history snapshot at `17:05:42Z` (`Timestamp=1794762342`). Exact individual request completion timestamps are unavailable in Locust CSV logs because Locust logs aggregate interval/summary statistics rather than per-request distributed tracing spans.*

#### Explanation of Rolling versus Cumulative Statistics
1. **Algorithm and Data Structure Divergence in Locust (`locust/stats.py`):**
   * The history row at `Timestamp=1794762342` reports **Rolling 50% = 900 ms** alongside **Total Median Response Time = 830 ms**. These values are **not identical**.
   * In Locust's `StatsCSVFileWriter._stats_history_data_rows()`, the percentile column `50%` is calculated via `StatsCSV._percentile_fields(use_current=True)` $\rightarrow$ `StatsEntry.get_current_response_time_percentile(0.50)`. This diffs current response counts against a cached dictionary snapshot from approximately 10 seconds prior (`CURRENT_RESPONSE_TIME_PERCENTILE_WINDOW = 10`), sorting bins in descending order (`reverse=True`).
   * Conversely, `Total Median Response Time` is calculated via `StatsEntry.median_response_time` $\rightarrow$ `median_from_dict(total, count)`. This operates directly on the cumulative, un-diffed `self.response_times` dictionary containing all requests completed since test inception, sorting in ascending order from the bottom up.
   * Because of window diffing and different calculation algorithms, the rolling 10-second percentile (900 ms) and cumulative median (830 ms) differ at $N=21$. They must not be conflated as identical.
2. **Measurement Scope Distinction:**
   * **The Full Run-Level Distribution (`locust_stats.csv`):** Because the periodic wave spends significant time at low concurrency (2 users), where response times are nominal (70ms–110ms), the cumulative median across all 655 requests settled at **110 ms**, and the 95th percentile at **290 ms**.
   * **The Peak 10-Second Rolling Window (`locust_stats_history.csv`):** In the 10th second of active load (`17:05:42Z`), load surged to 6 users and 21 requests completed, one of which took 4,298.74 ms. This single-threaded event loop blockage elevated the 10-second rolling window percentiles to **900 ms – 1,000 ms median** and **4,300 ms P95/P99**. These figures represent a **10-second rolling-window measurement**, **not an isolated one-second distribution**.
3. **Validation Requirement:** The new candidate experiment will record and evaluate **both** dimensions against these exact baseline baselines.

---

## 3. Candidate Configurations

### 3.1 Candidate A (The Sole Active Intervention)
* **CPU Request:** `100m` *(held constant)*
* **CPU Limit:** **`280m`** *(+40% increase from 200m; quota expands from 20ms to 28ms per 100ms)*
* **Memory Request:** `64Mi` *(held constant)*
* **Memory Limit:** `128Mi` *(held constant)*

#### Rationale for Isolating Candidate A
* **Pure Causal Attribution:** In the baseline run, average active CPU usage was $108.1\text{m}$ (well within the $100\text{m}$ request during valleys), yet throttling reached $87.36\%$ because the $200\text{m}$ ceiling clipped intra-second bursts. Changing *only* the limit from $200\text{m}$ to $280\text{m}$ isolates the effect of CFS quota elasticity.
* **Elimination of Scheduling Confounders:** Holding request at $100\text{m}$ ensures that the container's Linux CFS scheduling shares (`cpu.weight`) and Kubernetes node reservations remain identical to the baseline run.

### 3.2 Candidate B (Deferred Future Experiment)
* **CPU Request:** `210m`
* **CPU Limit:** `280m`
* **Memory Request:** `25Mi` (or `64Mi`)
* **Memory Limit:** `30Mi` (or `128Mi`)

#### Status of Candidate B
Candidate B is retained **strictly as a future separate experiment**. It will **not** be introduced into this first validation run. Combining a request increase (210m) with a limit increase (280m) would confound the results by simultaneously altering scheduler shares and quota ceilings.

---

## 4. Experimental Repeatability & Environmental Controls

### 4.1 Limitations of Single-Run Comparisons ($N=1$ vs $N=1$)
Comparing a single new candidate run against a single archived baseline run has inherent statistical limitations:
1. **Desktop Host Jitter:** In a local development environment (WSL2 / Kind), background host processes (antivirus, OS indexing, terminal activity) can cause transient CPU scheduling delays.
2. **Event Loop Micro-Timing:** A difference in the exact arrival order of HTTP requests from Locust can alter instantaneous socket queuing.
3. **Container State:** Cold start versus warm Node.js JIT compilation (V8 optimization) may influence the first few seconds of execution.

### 4.2 Repeatability Recommendations
* **Primary Recommendation:** For definitive statistical power, the project should ideally perform **three paired alternating runs** (Baseline $\rightarrow$ Candidate $\rightarrow$ Baseline $\rightarrow$ Candidate $\rightarrow$ Baseline $\rightarrow$ Candidate).
* **Scope for First Run:** In accordance with user direction, this protocol specifies a **single controlled run of Candidate A** as an initial evidence gate. If Candidate A shows clear positive or negative signals, a paired multi-run protocol can subsequently be commissioned.

### 4.3 Environmental Controls for the Validation Run
To minimize external variance, the following environmental controls must be maintained:
* **Host Quiescence:** No parallel IDE indexing, compilation, docker builds, or external load generators running during the 7-minute test window.
* **Preflight Quiescence Verification:** Node.js pod CPU usage must be verified at $\le 10\text{m}$ (idle) and CFS throttling at $0.0\%$ prior to starting Locust.
* **Identical Clock & Network Path:** Locust executed from the same local path targeting `http://127.0.0.1:18080`.

---

## 5. Telemetry Collection Plan

All telemetry must be captured at identical 15-second observation cadences using the existing collector infrastructure:

| Metric Name | Measurement Source | Sampling Cadence | Baseline Comparison Target |
| :--- | :--- | :---: | :--- |
| `throttled_period_ratio_1m` | Prometheus (`container_cpu_cfs_throttled_periods_total`) | 15s | Baseline Active Mean: 72.09%, Peak: 87.36% |
| `cfs_throttled_seconds_total` | Prometheus cumulative cgroup counter | 15s | Baseline Accumulated: 38.08 seconds |
| `cpu_usage_cores` | Prometheus (`rate(container_cpu_usage_seconds_total[1m])`) | 15s | Baseline Active Mean: 108.1m, Peak: 180.9m |
| `cfs_quota_us` / `cfs_period_us` | Node cgroup `/sys/fs/cgroup/cpu.max` | Preflight | Baseline: 20000 / 100000; Candidate: 28000 / 100000 |
| Aggregated Median Latency | Locust `locust_stats.csv` (Aggregated) | Run End | Baseline: 110 ms |
| Aggregated P95 / P99 Latency | Locust `locust_stats.csv` (Aggregated) | Run End | Baseline: P95 = 290 ms, P99 = 1,300 ms |
| Max Response Time | Locust `locust_stats.csv` & `locust_stats_history.csv` | Run End / Snapshot | Baseline: 4,298.74 ms (recorded at snapshot `17:05:42Z`)* |
| Peak 10-Second Rolling Window Latency | Locust `locust_stats_history.csv` (Rolling 10s Window) | 1s | Baseline Peak Rolling Window: 50% = 900–1,000ms, P95/P99 = 4,300ms, Total Median = 830ms |
| Completed Requests / RPS | Locust `locust_stats.csv` | Run End | Baseline: 655 requests, 5.44 RPS |
| Request Failures | Locust `locust_failures.csv` | Run End | Baseline: 0 failures |
| Pod Restarts | Kubelet Pod Status | Continuous | Baseline: 0 restarts during active run |
| Host CPU Utilization | Prometheus (`node_cpu_seconds_total`) | 15s | Verify host has $\ge 50\%$ idle capacity |

---

## 6. Comparative Evaluation Framework (No Arbitrary Thresholds)

In accordance with review instructions, **arbitrary numerical thresholds (e.g. $<50\%$ throttling, $<250\text{ms}$ latency) have been removed.**  
The evaluation will report objective empirical shifts between the baseline and candidate runs across seven core dimensions:

### 6.1 Evaluation Dimensions
1. **CFS Throttling Shift:**
   $$\Delta \text{Throt}_{\text{mean}} = \text{Candidate Mean Throt} - 72.09\%$$
   $$\Delta \text{Throt}_{\text{peak}} = \text{Candidate Peak Throt} - 87.36\%$$
   $$\Delta \text{Throt}_{\text{sec}} = \text{Candidate Throttled Seconds} - 38.08\text{s}$$
2. **Latency Distribution Shift:**
   * Relative change in aggregated P50, P95, and P99 latency across all completed requests.
   * Relative change in peak 10-second rolling-window latency (rolling 50%, rolling P95, and cumulative Total Median).
   * Comparison of maximum response time recorded by snapshots (baseline: 4,298.74 ms).
3. **CPU Utilization Shift:**
   * Did observed active CPU usage increase above the historical $180.9\text{m}$ ceiling, confirming that the container consumed the newly available quota?
4. **Throughput & Integrity:**
   * Completed requests (baseline: 655 across the 120-second active periodic workload generation phase) and request failure rate (baseline: 0).
5. **Stability:**
   * Pod restarts during active load (must remain 0).

### 6.2 Empirical Outcome Interpretation
* **Evidence of Positive Effect:** Measurable downward shift in active throttling ratio ($\Delta \text{Throt} < 0$), reduction in throttled seconds, and a downward shift in aggregated and peak 10-second rolling-window P95/P99 response times while maintaining $\ge 655$ requests.
* **Evidence of Insufficiency:** Throttling ratio and throttled seconds remain essentially unchanged ($\Delta \text{Throt} \approx 0$), and peak 10-second rolling-window latency continues to exceed $3,000\text{ms}$. This would confirm Hypothesis $H_0$ — that a single-threaded 50ms compute loop cannot be accommodated by small quota expansions.
* **Evidence of Regression:** Any increase in latency, decrease in throughput, or emergence of HTTP failures.
* **Inconclusive Run Criteria:**
  * Host CPU idle drops below $15\%$ (external host contention).
  * Pod experiences a restart or container restart mid-run.
  * Telemetry collection suffers sample loss ($> 1$ missing 15s scrape).

---

## 7. Safety, Rollback, and Artifact Protection

### 7.1 Rollback Procedure
Immediately upon conclusion of the test (or if an abort trigger occurs), the deployment will be restored to the exact historical baseline:
```bash
kubectl set resources deployment node-app -n validation \
  --requests=cpu=100m,memory=64Mi \
  --limits=cpu=200m,memory=128Mi
kubectl rollout status deployment/node-app -n validation
```
* Verification: Inspect `kubectl get deployment node-app -n validation -o yaml` to verify that CPU limit is restored to `200m`.

### 7.2 Abort Triggers
The test runner must immediately abort Locust and execute rollback if:
* Any HTTP 5xx responses or connection dropouts appear during the first 30 seconds.
* Pod restart count increases by $\ge 1$.
* Host OS system load exceeds available physical core count.

### 7.3 Artifact Protection
* **Dedicated Run Directory:** All output artifacts will be written to a new directory: `run_records/node-periodic-val280m-r1-<timestamp>/`.
* **Zero Modification of Historical Runs:** All historical run directories (`run_records/node-*/` and `dataset_schema_v1/validated_runs_phase26/`) remain strictly read-only.
* **Namespace Isolation:** Namespace `default` (`php-apache`) will not be contacted.

---

## 8. Risks and Limitations

1. **Single-Threaded Head-of-Line Blocking:** Because `/cpu-work` runs a synchronous while loop, requests that arrive during an ongoing compute loop must wait in the TCP socket backlog. Quota expansion to 280m increases CPU burst speed but does not enable concurrent request execution in a single-threaded runtime.
2. **Intra-Second Quota Mechanics:** A 280m limit allows 28ms per 100ms. A 50ms compute request will still require two CFS periods ($28\text{ms} + 22\text{ms}$) to complete, meaning some non-zero level of CFS throttling is mathematically expected to persist.
3. **Host-Level Contention:** In a single-node desktop environment, background processes can introduce noise that cannot be completely eliminated.

---

## 9. Estimated Execution Timeline

| Step | Phase Description | Duration |
| :---: | :--- | :---: |
| **0** | Preflight checks & host quiescence verification | 1 min |
| **1** | Apply Candidate A (CPU limit = 280m) & verify rollout | 1 min |
| **2** | Pre-start baseline collection (idle pod) | 2 min |
| **3** | Active periodic Locust load execution | 2 min |
| **4** | Post-run cooldown observation | 3 min |
| **5** | Rollback to baseline (200m) & verify | 1 min |
| **6** | Telemetry ingestion, alignment, and comparative analysis | 2 min |
| **Total** | **Controlled Validation Protocol** | **~12 min** |

---

## 10. Summary & Sign-Off Status

This revised protocol:
1. **Preserves Candidate A** as the sole intervention (changing only CPU limit to 280m).
2. **Reconciles historical latency provenance** by explicitly documenting both run-level aggregated metrics and peak interval snapshots.
3. **Removes all arbitrary numerical success gates**, establishing an empirical baseline-vs-candidate comparative framework.
4. **Documents single-run vs multi-run repeatability considerations**.
5. **Defers Candidate B** strictly to a future separate experiment.
6. **Reiterates strict protection of the PHP reference workload**.

**Execution Status:**  
This document is **a design specification only**. In accordance with instructions, **no benchmarks have been executed, no cluster state modified, and no code changed**. Execution awaits explicit user approval.
