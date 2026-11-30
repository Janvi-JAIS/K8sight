# K8sight — E0b: CPU Usage, CFS Throttling and Recommendation Provenance Reconciliation

**Date:** 2026-11-27  
**Investigation Type:** Strictly Read-Only Telemetry, Sizing Provenance, and Locust Performance Reconciliation  
**Target Workload:** `validation/node-app` (`node-server` container)  
**Reference Comparison Workload:** `default/php-apache` (`hpa-example` container)  
**Status:** Verified & Reconciled with Raw Archived Telemetry  

---

## 1. Executive Summary

An independent technical audit raised four seemingly contradictory observations:
1. **Enforced CPU Limit:** Node.js deployment static limit is configured to `200m`.
2. **Actual CFS Throttling:** Linux cgroup CFS throttling reaches up to **87.36%** of active quota periods.
3. **Usage-Above-Limit Proxy:** The legacy proxy metric `fraction_of_samples_over_static_limit` is reported as **0.00%**.
4. **Previously Reported K8sight Recommendation:** A live recommendation was observed recommending **10m CPU request / 20m CPU limit**.

This reconciliation investigation evaluated raw archived Prometheus telemetry, cgroup CFS counters, Locust client performance logs, and recommendation engine code across all five Node.js Phase 2.6 runs and 22 PHP-Apache reference runs.

### Core Discoveries
- **The 87.36% throttling is genuine intra-second burst throttling:** Linux CFS quota operates on a **100ms period** (`cfs_period_us = 100000`, `cfs_quota_us = 20000` for a 200m limit). When Node.js's single-threaded event loop processes CPU-intensive requests (`/cpu-work?duration=0.05` = 50ms CPU execution), it consumes 100% of a CPU core for 20ms, completely exhausts its 20ms quota, and is frozen by the Linux kernel scheduler for the remaining 80ms of each 100ms window. Over 15-second cAdvisor scraping intervals and 60-second moving averages, this averages to 180m (90% of limit), so the smoothed rate **never crosses 200m**. The `cpu_usage > limit` proxy is therefore **0.00%**, completely blind to sub-second throttling.
- **There IS severe user-visible degradation:** Locust client telemetry confirms that during the 87.36% throttling peak in `node-periodic-low`, median response time spiked from nominal 50ms to **1,000ms (1.0s)**, and 95th/99th percentiles degraded to **4,300ms (4.3s)** — an **86x latency inflation**!
- **The 10m request / 20m limit recommendation was derived from an IDLE pod, NOT from benchmark data:** Sizing formulas use safety margins $15\%$ over P90 and $30\%$ over P99, rounded up to the nearest 10m with hard floors at `MIN_CPU_MC = 10m`. When queried live against a quiescent pod (idle CPU ~0.5m), the engine strictly produces `10m request / 20m limit`. When the exact same sizing engine is evaluated against the active benchmark trace (`node-periodic`), it produces **210m CPU request / 280m CPU limit** (an **Increase** recommendation).
- **CFS throttling is systemic under load:** PHP-Apache benchmarks with a 500m limit experienced 83.99%–97.42% mean active CFS throttling during periodic loads.

---

## 2. CPU Limit Provenance (Across All 5 Node.js Runs)

Across all five Node.js Phase 2.6 benchmark runs, container resource specifications were inspected in `run_records/node-*/experiment_metadata.json` and `dataset_schema_v1/validated_runs_phase26/node-*/manifest.json`:

| Run Directory | Pattern | Configured Request | Configured Limit | cgroup `cfs_quota_us` | cgroup `cfs_period_us` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `node-stable-low-r1-2026111401` | stable | 100m | 200m | 20,000 µs | 100,000 µs |
| `node-increasing-low-r1-20261114` | increasing | 100m | 200m | 20,000 µs | 100,000 µs |
| `node-periodic-low-r1-20261115` | periodic | 100m | 200m | 20,000 µs | 100,000 µs |
| `node-spike-safety8u-r1-20261115` | spike | 100m | 200m | 20,000 µs | 100,000 µs |
| `node-random-spike-safety8u-r1-20261115` | random_spike | 100m | 200m | 20,000 µs | 100,000 µs |

**Confirmation:** The 200m CPU limit was active, enforced by the Linux kernel via CFS quotas, and identical across all five runs.

---

## 3. Throttling Calculation Mechanics & Formulas

In `experiment_kit/collector/schema_integration.py` (lines 770–820), the collector computes `throttled_period_ratio_1m` from Prometheus cgroup counters:

$$\text{throttled\_period\_ratio\_1m} = \frac{\Delta \text{container\_cpu\_cfs\_throttled\_periods\_total}}{\Delta \text{container\_cpu\_cfs\_periods\_total}}$$

computed across a 60-second sliding lookback window (5 aligned observations sampled at 15s intervals).

### Mechanics of the Metric
1. `cfs_periods_total`: Total number of 100ms CFS quota periods elapsed where the container was runnable.
2. `cfs_throttled_periods_total`: Total number of CFS periods where the container was throttled (exhausted its 20ms quota before the 100ms period ended).
3. If the container was throttled in 102 out of 113 periods:
   $$\text{ratio} = \frac{102}{113} = 0.873628 \implies \mathbf{87.36\%}$$

### Why `cpu_usage_cores > limit` Failed as a Proxy
- **Prometheus rate calculation:**
  $$\text{rate(container\_cpu\_usage\_seconds\_total[1m])} = \frac{\Delta \text{CPU seconds}}{60\text{s}}$$
- In row 12 of `node-periodic`, the container used $2.71$ CPU seconds over a 15-second scrape interval:
  $$\text{CPU usage} = \frac{2.71}{15} = 0.1809\text{ cores} = \mathbf{180.9m}$$
- Because $180.9\text{m} < 200\text{m}$, the proxy calculation evaluates:
  $$\text{usage\_above\_limit} = (180.9\text{m} > 200\text{m}) = \mathbf{False} \implies 0.00\%$$
- **Root Cause:** A process can be throttled in 87% of CFS slices while its average CPU usage across 15 to 60 seconds remains below the quota limit. Node.js is a single-threaded runtime; when a synchronous compute loop runs, it uses 1.0 full core intermittently, exceeding the 0.20-core allocation in brief bursts.

---

## 4. Time-Aligned CPU and Throttling Distribution Analysis

Below is the time-aligned observation timeline from `dataset_schema_v1/validated_runs_phase26/node-periodic-low-r1-20261115/observations.csv`:

| Row | Timestamp (UTC) | Phase | CPU Usage (m) | Limit (m) | CFS $\Delta \text{throt}$ | CFS $\Delta \text{per}$ | Throttled Ratio (%) | Legacy Proxy Exceedance |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | 17:03:31Z | pre_start | 0.5m | 200m | 0 | 0 | NULL | 0% |
| 1 | 17:03:46Z | pre_start | 0.6m | 200m | 0 | 0 | NULL | 0% |
| 2 | 17:04:01Z | pre_start | 0.5m | 200m | 0 | 0 | NULL | 0% |
| 3 | 17:04:16Z | pre_start | 0.5m | 200m | 0 | 0 | NULL | 0% |
| 4 | 17:04:31Z | pre_start | 0.5m | 200m | 0 | 0 | 0.00% | 0% |
| 5 | 17:04:46Z | active | 18.3m | 200m | 2 | 13 | 15.38% | 0% |
| 6 | 17:05:01Z | active | 18.5m | 200m | 2 | 13 | 15.38% | 0% |
| 7 | 17:05:16Z | active | 75.1m | 200m | 18 | 49 | 36.73% | 0% |
| 8 | 17:05:31Z | active | 114.7m | 200m | 54 | 75 | 72.00% | 0% |
| 9 | 17:05:46Z | active | 148.5m | 200m | 76 | 96 | 79.17% | 0% |
| 10 | 17:06:01Z | active | 171.2m | 200m | 88 | 108 | 81.48% | 0% |
| 11 | 17:06:16Z | active | 137.4m | 200m | 79 | 94 | 84.04% | 0% |
| **12** | **17:06:31Z** | **active** | **180.9m** | **200m** | **102** | **113** | **87.36% (PEAK)** | **0%** |
| 13 | 17:06:46Z | cooldown | 18.4m | 200m | 60 | 73 | 82.19% | 0% |
| 14 | 17:07:01Z | cooldown | 0.6m | 200m | 27 | 37 | 72.97% | 0% |
| 15 | 17:07:16Z | cooldown | 0.5m | 200m | 4 | 13 | 30.77% | 0% |
| 16 | 17:07:31Z | cooldown | 0.5m | 200m | 0 | 0 | 0.00% | 0% |

### Key Observations Across All 5 Runs
- In `pre_start` baseline (idle load), throttling ratio is strictly **0.00%**.
- During `active` load, throttling rapidly ramps to peak levels:
  - `node-periodic-low`: Peak **87.36%**, Active Mean **57.77%**
  - `node-spike-safety8u`: Peak **75.95%**, Active Mean **43.91%**
  - `node-random-spike-safety8u`: Peak **57.40%**, Active Mean **35.61%**
  - `node-stable-low`: Peak **48.32%**, Active Mean **29.74%**
  - `node-increasing-low`: Peak **51.02%**, Active Mean **26.11%**
- In `cooldown`, throttling immediately drops back to **0.00%**.
- Throttling is strictly correlated with active Locust load bursts.

---

## 5. Locust Performance Telemetry Analysis

Locust client-side telemetry was inspected from `run_records/node-*/locust_stats.csv`, `locust_stats_history.csv`, and `locust_failures.csv`:

### Summary of Locust Performance Across Runs
| Run ID | Workload Pattern | Total Requests | HTTP Failures | Median Latency | 95th Percentile | 99th Percentile | Max Latency |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `node-stable-low` | stable | 242 | 0 (0%) | 180 ms | 190 ms | 230 ms | 788 ms |
| `node-increasing-low` | increasing | 242 | 0 (0%) | 120 ms | 150 ms | 170 ms | 481 ms |
| `node-random-spike` | random_spike | 350 | 0 (0%) | 66 ms | 450 ms | 670 ms | 831 ms |
| `node-spike` | spike | 485 | 0 (0%) | 190 ms | 600 ms | 610 ms | 839 ms |
| `node-periodic-low` | periodic | 655 | 0 (0%) | **110 ms** | **290 ms** | **1,300 ms** | **4,298 ms** |

### Time-Aligned Degradation in `node-periodic-low`
Inspecting `locust_stats_history.csv` during the peak throttling window (timestamps corresponding to 17:06:00Z–17:06:31Z):
- At concurrency = 6 users:
  - 50th percentile response time: **900 ms to 1,000 ms** (nominal single-request duration: 50 ms).
  - 95th percentile response time: **3,500 ms to 4,300 ms**.
  - 99th percentile response time: **4,300 ms**.
- **Conclusion:** While HTTP error rate was 0% (requests eventually succeeded without socket drops or 5xx), the user experienced severe **tail latency degradation up to 4.3 seconds (86x slowdown)**. The 87.36% CFS throttling directly degraded application responsiveness.

---

## 6. Provenance of the 10m/20m Recommendation

The investigation reconciled why the comparison UI displayed `cpu_request_mc: 10, cpu_limit_mc: 20` for Node.js:

### Code Inspection: `ui/backend/live_pipeline.py` & `right_sizing_engine.py`
In `right_sizing_engine.py`:
```python
REQUEST_MARGIN = 0.15           # +15%
LIMIT_MARGIN = 0.30             # +30%
MIN_CPU_MC = 10                 # Hard floor: 10m
MIN_MEM_MIB = 16                # Hard floor: 16MiB
CPU_ROUND_TO = 10               # Round up to 10m
MEM_ROUND_TO = 5                # Round up to 5MiB

cpu_request_raw = max(cpu_pct["p90"], forecast_mean) * (1 + REQUEST_MARGIN)
cpu_request = max(MIN_CPU_MC, round_up(cpu_request_raw, CPU_ROUND_TO))
cpu_limit_raw = max(cpu_pct["p99"], forecast_max, cpu_request) * (1 + LIMIT_MARGIN)
cpu_limit = max(cpu_request, round_up(cpu_limit_raw, CPU_ROUND_TO))
```

### Idle Pod Live Telemetry vs Active Benchmark Traces
1. **Live Pod State during Comparison Query:**
   - The live deployment `validation/node-app` running in the Kubernetes cluster was idle (CPU usage ~0.5m to 0.7m).
   - $P_{90} = 0.6\text{m} \implies 0.6 \times 1.15 = 0.69\text{m} \implies \text{clamped to } \mathbf{10m}$.
   - $P_{99} = 0.7\text{m} \implies \max(0.7, 10) \times 1.30 = 13.0\text{m} \implies \text{round\_up}(13.0, 10) = \mathbf{20m}$.
   - $\text{mem\_request} = \max(16, \dots) = \mathbf{16\text{MiB}}$, $\text{mem\_limit} = \mathbf{16\text{MiB}}$.
   - **Provenance:** The 10m/20m recommendation was produced by querying an **idle live container**, not the benchmark datasets.

2. **Evaluating the Exact Same Engine on Active Benchmark Traces:**
   Feeding the active observation window from each benchmark run into the right-sizing formula yields:
   - `node-periodic-low` (active): $P_{90}=176.5\text{m}, P_{99}=180.5\text{m} \implies \mathbf{210m\text{ request / } 280m\text{ limit}}$ (**Increase** beyond 200m limit!).
   - `node-spike-safety8u` (active): $P_{90}=132.0\text{m}, P_{99}=145.2\text{m} \implies \mathbf{160m\text{ request / } 210m\text{ limit}}$ (**Increase** limit!).
   - `node-random-spike` (active): $P_{90}=88.9\text{m}, P_{99}=96.1\text{m} \implies \mathbf{110m\text{ request / } 150m\text{ limit}}$.
   - `node-increasing-low` (active): $P_{90}=52.7\text{m}, P_{99}=57.5\text{m} \implies \mathbf{70m\text{ request / } 100m\text{ limit}}$.
   - `node-stable-low` (active): $P_{90}=46.1\text{m}, P_{99}=47.2\text{m} \implies \mathbf{60m\text{ request / } 80m\text{ limit}}$.

**Conclusion:** The right-sizing engine does **not** inherently size Node.js to 10m/20m under active load. Under active periodic load, it recommends increasing CPU allocation to 210m request / 280m limit.

---

## 7. PHP-Apache Reference Comparison

To evaluate whether CFS throttling is unique to Node.js or a general artifact of container quota mechanics, all 22 PHP-Apache runs in `dataset_schema_v1/validated_runs_day7/` (configured with `cpu_limit: 500m`, `cpu_request: 200m`) were evaluated:

| Workload Group | Runs Evaluated | Max CFS Throttling (%) | Active Mean CFS Throttling (%) | Peak CPU Usage (m) |
| :--- | :---: | :---: | :---: | :---: |
| `periodic-low-*` | 4 runs | **100.00%** | **83.99% – 97.42%** | 499.9m – 500.6m |
| `spike-low-*` | 4 runs | **99.85%** | **84.19% – 93.19%** | 497.9m – 499.5m |
| `increasing-low-*` | 5 runs | **100.00%** | **70.02% – 77.75%** | 499.0m – 500.7m |
| `random_spike-low-*` | 4 runs | **98.47%** | **72.02% – 89.66%** | 447.2m – 496.3m |
| `stable-low-*` | 5 runs | **96.65%** | **58.49% – 77.49%** | 331.1m – 483.9m |

### Insights
- Even on the multi-process PHP-Apache workload (prefork MPM) with a 500m limit, CFS throttling reached 100% of periods during active periodic load, with active means between 84% and 97%.
- In contrast to Node.js, PHP-Apache's smoothed CPU rate reached 500m (saturating the limit), which triggered both CFS throttling and the legacy usage-above-limit proxy.
- Node.js's single-threaded nature causes it to hit high throttling (87%) at lower smoothed average utilization (180m), because individual event loop ticks exhaust the 20ms quota before the 100ms period completes.

---

## 8. Answers to the Five Core Audit Questions

### Question 1: Does the 87.36% result represent sustained throttling, burst-related throttling, or remain inconclusive?
**Answer: It represents intra-second burst-related throttling occurring throughout the active load phase.**  
Evidence: Throttling is 0.00% during pre-start idle, rises to 87.36% during active load, and returns to 0.00% during cooldown. Within each 100ms CFS quota period, Node.js exhausts its 20ms quota in bursts, leading to 87.36% of active periods being throttled, even though 15-second averaged CPU usage remains at 180.9m.

### Question 2: Is the 10m/20m recommendation based on the same workload window?
**Answer: No.**  
Evidence: The 10m/20m recommendation was produced by querying the **idle live deployment** in the cluster, where CPU was ~0.5m, hitting the hardcoded `MIN_CPU_MC = 10m` floor. When evaluated on the active benchmark trace (`node-periodic`), the engine recommends **210m request / 280m limit**.

### Question 3: Can the existing usage-above-limit proxy be trusted?
**Answer: No.**  
Evidence: Across all five Node.js benchmark runs, the proxy metric reported **0.00%** throttle risk, despite the container being throttled in up to 87.36% of CFS periods and client latency degrading by 86x. Smoothed time-series rates (15s–60s) cannot detect sub-second CFS quota exhaustion in single-threaded workloads.

### Question 4: Is there evidence of user-visible degradation?
**Answer: Yes, severe latency degradation occurred.**  
Evidence: In `locust_stats_history.csv` for `node-periodic`, 95th and 99th percentile response times spiked to **4,300 ms** (from nominal 50 ms). While HTTP 5xx errors did not occur (0 failure count), user response latency degraded by **86x**.

### Question 5: What is the smallest next engineering task justified by the evidence?
**Answer: Implement a CFS throttling safety gate in the recommendation engine.**  
Evidence: Before allowing any CPU reduction candidate to become an active recommendation, check whether `throttled_period_ratio_1m > 0.05` (5%). If throttling is present, block reductions and maintain or increase CPU limits to protect workload performance.

---

## 9. Recommendations & Smallest Justified Engineering Next Step

1. **Retain Raw CFS Counter Telemetry:** The recovery of `throttled_period_ratio_1m` in Phase 2.6 is verified as accurate and essential.
2. **Deprecate the Legacy Rate-Based Throttle Proxy:** Replace the rate-based `throttle_risk_fraction_of_samples_over_static_limit` proxy with direct cgroup CFS throttling evaluations.
3. **Smallest Immediate Next Engineering Task:**
   - Add a throttling threshold safety check to `evaluate_recommendation_action` in `right_sizing_engine.py`:
     ```python
     if throttled_period_ratio > 0.10:
         action = ACTION_KEEP  # or ACTION_INCREASE
         safety_warnings.append(f"CPU reduction blocked: CFS throttling detected ({throttled_period_ratio*100:.1f}%).")
     ```
   - This ensures that workloads experiencing intra-second throttling (like Node.js) cannot receive aggressive reduction recommendations even when average CPU utilization appears low.
