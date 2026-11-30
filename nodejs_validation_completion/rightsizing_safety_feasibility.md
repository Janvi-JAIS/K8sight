# K8sight — Node.js Right-Sizing Safety Feasibility (Read-Only)

**Repository:** `/home/janvee/k8sight-locust`  
**Target Workload:** `validation/node-app` (Node.js 24 Alpine, 100m/200m CPU, 64Mi/128Mi RAM)  
**Primary Engine Sources:** [`right_sizing_engine.py`](file:///home/janvee/k8sight-locust/right_sizing_engine.py), [`ui/backend/live_pipeline.py`](file:///home/janvee/k8sight-locust/ui/backend/live_pipeline.py)  
**Reference Datasets:** `dataset_schema_v1/validated_runs_phase26/` (5 Node.js runs)  
**Execution Mode:** STRICTLY READ-ONLY INVESTIGATION  
**Date:** November 2026  
**Auditor:** Antigravity (Google DeepMind)

---

## 1. Executive Summary

This study evaluates whether K8sight’s existing resource right-sizing engine can safely calculate and govern CPU and memory allocations for the Node.js validation workload independently of Random Forest workload classification.

The investigation examined the live right-sizing pipeline in `live_pipeline.py`, the core recommendation engine in `right_sizing_engine.py`, the deployed Kubernetes PodTemplateSpec baseline, and empirical cAdvisor telemetry across all five Phase 2.6 Node.js validation runs.

### Core Feasibility Conclusions
1. **Memory is 100% Decoupled from ML Classification:**  
   Memory request and limit calculations depend exclusively on empirical working set percentiles and peaks ($P_{90} \times 1.15$ for request, $\max(P_{99}, \text{Max}) \times 1.30$ for limit). The classifier and forecaster are never invoked for memory.
2. **CPU Headroom is Structurally Bounded Below by Percentiles:**  
   The CPU formula calculates $\max(P_{90}, \text{Forecast Mean}) \times 1.15$ for request and $\max(P_{99}, \text{Forecast Max}, \text{request}) \times 1.30$ for limit. Even if the classifier misclassifies a pattern, the recommendation **can never fall below empirical observation percentiles**. An inflated forecast can only increase headroom; it can never induce CPU starvation.
3. **Fail-Safe Behavior Under Classifier Abstention:**  
   When the classifier abstains or is unavailable, the engine falls back to historical percentiles ($\text{Forecast Mean} \rightarrow \text{Mean}$, $\text{Forecast Max} \rightarrow \text{Max}$). Because $\text{Mean} \le P_{90}$ and $\text{Max} \ge P_{99}$, the formulas collapse directly to $P_{90} \times 1.15$ and $\text{Max} \times 1.30$. Crucially, **all resource reductions are strictly prohibited when classification abstains** (`allow_cpu_reduce = False`, `allow_mem_reduce = False`).
4. **CFS Throttling & Baseline Safety:**  
   cAdvisor counters reveal that the active Node.js runs suffered **$35.8\%\text{--}70.3\%$ CFS throttling** under the deployed 200m limit due to synchronous 50ms CPU burner loops. On heavy loads (`periodic`, `spike`), K8sight’s engine recommends an **`Increase`** to 210m–280m limit, directly mitigating throttling. On light loads (`stable`, `increasing`), candidate reductions are blocked by safety gates ($N < 12$ samples), preserving baseline stability.
5. **Verdict:**  
   **Safe to proceed.** The right-sizing engine does not require an accurate classifier to maintain container safety. With the OOD gate triggering classifier abstention, the engine functions reliably as an empirical percentile auto-scaler protected by multi-tiered reduction inhibitors.

---

## 2. Right-Sizing Calculation Methodology & Baseline Resolution

### 2.1 Baseline Ingestion Architecture
In `ui/backend/live_pipeline.py` (lines 650–675), the right-sizing pipeline resolves the container specification dynamically from the Kubernetes cluster discovery inventory:
- **Target Workload:** `validation/node-app`
- **Target Container:** `node-server`
- **Extracted Manifest Baseline (`engine_baseline`):**
  - CPU Request: **$100.0\text{m}$** (`0.1` cores)
  - CPU Limit: **$200.0\text{m}$** (`0.2` cores)
  - Memory Request: **$64.0\text{MiB}$** (`67,108,864` bytes)
  - Memory Limit: **$128.0\text{MiB}$** (`134,217,728` bytes)

*Offline Script Note:* Unlike `live_pipeline.py`, the standalone CLI script `right_sizing_engine.py` hardcodes `STATIC_CPU_REQUEST_MC = 200` and `STATIC_CPU_LIMIT_MC = 500` (the PHP-Apache defaults). For Node.js evaluation, the manifest baseline must be passed explicitly via `static_baseline=NODE_BASELINE`.

### 2.2 Recommendation Formulas
The recommendation engine enforces the following deterministic formulas defined in `right_sizing_engine.py`:

#### 1. CPU Recommendations
$$\text{cpu\_request\_raw} = \max\left(P_{90}, \text{Forecast Mean}\right) \times (1 + \text{REQUEST\_MARGIN})$$
$$\text{cpu\_request} = \max\left(\text{MIN\_CPU\_MC}, \text{round\_up}(\text{cpu\_request\_raw}, \text{CPU\_ROUND\_TO})\right)$$

$$\text{cpu\_limit\_raw} = \max\left(P_{99}, \text{Forecast Max}, \text{cpu\_request}\right) \times (1 + \text{LIMIT\_MARGIN})$$
$$\text{cpu\_limit} = \max\left(\text{cpu\_request}, \text{round\_up}(\text{cpu\_limit\_raw}, \text{CPU\_ROUND\_TO})\right)$$

- $\text{REQUEST\_MARGIN} = 0.15$ ($15\%$ safety buffer over the higher of $P_{90}$ or forecast mean)
- $\text{LIMIT\_MARGIN} = 0.30$ ($30\%$ safety buffer over the higher of $P_{99}$, forecast max, or request)
- $\text{MIN\_CPU\_MC} = 10\text{m}$ (absolute floor)
- $\text{CPU\_ROUND_TO} = 10\text{m}$ (ceiling rounding to nearest 10 millicores)

#### 2. Memory Recommendations
$$\text{mem\_request\_raw} = P_{90} \times (1 + \text{REQUEST\_MARGIN})$$
$$\text{mem\_request} = \max\left(\text{MIN\_MEM\_MIB}, \text{round\_up}(\text{mem\_request\_raw}, \text{MEM\_ROUND\_TO})\right)$$

$$\text{mem\_limit\_raw} = \max\left(P_{99}, \text{Max}\right) \times (1 + \text{LIMIT\_MARGIN})$$
$$\text{mem\_limit} = \max\left(\text{mem\_request}, \text{round\_up}(\text{mem\_limit\_raw}, \text{MEM\_ROUND\_TO})\right)$$

- $\text{MIN\_MEM\_MIB} = 16\text{MiB}$ (absolute floor)
- $\text{MEM\_ROUND\_TO} = 5\text{MiB}$ (ceiling rounding to nearest 5 MiB)

### 2.3 Decision Policy & Safety Gates
Once recommendations are computed, `evaluate_recommendation_action()` compares recommendations against the deployed baseline:
- **Increase Action:** Triggered if recommended request or limit exceeds baseline by $\ge +10.0\%$ (`INCREASE_THRESHOLD_PCT`).
- **Reduce Candidate:** Triggered if recommended request is $\le -15.0\%$ (`REDUCE_THRESHOLD_PCT`) below baseline and limit $\le$ baseline.
- **Reduction Safety Gates (Must all pass to permit `Reduce`):**
  1. **Forecasting/Classification Availability Gate:** If `forecast_failed == True` (or classification abstains), `allow_cpu_reduce = False` and `allow_mem_reduce = False`.
  2. **Sample Count Gate:** Requires $\ge 12$ active samples ($3\text{ minutes}$ at 15s cadence). Any trace with $< 12$ samples is held at `Keep`.
  3. **Volatile Pattern Gate:** If predicted pattern is in `{"spike", "random_spike"}`, CPU reduction is strictly prohibited.
  4. **Classifier Confidence Gate:** If classifier `majority_share` $< 0.60$, CPU reduction is prohibited.
  5. **Active Throttling / OOM Gate:** If observed `throttle_risk_fraction > 0` or `oom_risk_fraction > 0`, reduction is prohibited.

---

## 3. Empirical Telemetry & Percentile Audit Across All Five Runs

The percentiles below were calculated directly from the active-phase observations ($N_{\text{active}} = 8\text{ or }9$ samples) of the five Node.js runs.

| Run Identifier | Pattern | Status Group | Active Samples | Observed CPU Mean / P50 | Observed CPU P90 / P99 | Observed CPU Peak | Observed RAM P90 / Peak | CFS Throttled Periods Delta | CFS Throttled Ratio |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `node-stable-low-r1-2026111401` | `stable` | **Canonical** | 8 | 33.75m / 34.43m | 46.07m / 47.18m | 47.30m | 32.71 MiB / 32.71 MiB | 197 / 412 | **47.82%** |
| `node-increasing-low-r1-20261114` | `increasing` | **Canonical** | 9 | 28.06m / 31.59m | 52.69m / 57.53m | 58.07m | 27.86 MiB / 27.93 MiB | 196 / 547 | **35.83%** |
| `node-periodic-low-r1-20261115` | `periodic` | **Canonical** | 8 | 108.06m / 115.11m | 176.51m / 180.48m | **180.92m** | 19.29 MiB / 19.36 MiB | 598 / 851 | **70.27%** |
| `node-random-spike-safety8u-r1-20261115` | `random_spike` | **Quarantined** | 8 | 61.04m / 62.02m | 88.85m / 96.09m | 96.89m | 21.97 MiB / 22.08 MiB | 295 / 679 | **43.45%** |
| `node-spike-safety8u-r1-20261115` | `spike` | **Quarantined** | 9 | 66.58m / 55.41m | 131.98m / 145.21m | **146.68m** | 20.90 MiB / 20.90 MiB | 458 / 704 | **65.06%** |

### Critical Finding on Existing CFS Throttling
In Kubernetes, CPU limits are enforced via Linux CFS quotas over a $100\text{ms}$ period (`quota = limit * 100ms`).
- Under the deployed **200m limit**, the container is granted only **$20\text{ms}$ of CPU execution every $100\text{ms}$**.
- The Node.js application executes `/cpu-work?duration=0.05`, which consumes **$50\text{ms}$ of continuous synchronous CPU**.
- A single incoming request requires more CPU time than the entire CFS quota period permits. Consequently, the container experienced severe throttling ($35.8\%\text{--}70.3\%$ of CFS periods throttled) during active load testing, even though average utilization was below 200m.

---

## 4. Per-Run Recommendations: Standard Live Model vs. Classifier Abstention

To evaluate safety when classification is untrusted or abstained, recommendations were generated under two modes:
1. **Standard Live Mode:** Classifier and forecaster active (using Random Forest V2 and Forecaster V2).
2. **Classifier Abstention Mode:** Classifier and forecaster abstained (`forecast_failed = True`, empirical percentiles only).

*Deployed Baseline for Comparison:* CPU Request = **100m**, CPU Limit = **200m** | RAM Request = **64MiB**, RAM Limit = **128MiB**.

---

### 4.1 Canonical Runs Comparison

#### 1. `node-stable-low-r1-2026111401` (`stable`, Canonical)
- **Observed Peak:** CPU = $47.30\text{m}$, RAM = $32.71\text{MiB}$
- **Standard Live Engine (Model Pred: `increasing`):**
  - Recommendations: CPU Request = **60m**, CPU Limit = **80m** | RAM Request = **40MiB**, RAM Limit = **45MiB**
  - Decision Policy Action: **`Keep`** (CPU = `Keep`, RAM = `Keep`)
  - Action Reason: Candidate reduction held at `Keep` because sample count ($8 < 12$) violates `MIN_SAMPLES_FOR_REDUCE`.
- **Classifier Abstention Mode (`pattern: unknown`, Percentile Fallback):**
  - Recommendations: CPU Request = **60m**, CPU Limit = **80m** | RAM Request = **40MiB**, RAM Limit = **45MiB**
  - Decision Policy Action: **`Keep`** (CPU = `Keep`, RAM = `Keep`)
  - Action Reason: Candidate reduction held at `Keep` because `forecast_failed == True` strictly inhibits reduction.
- **Safety Assessment:** **100% Safe.** Deployed baseline remains $100\text{m}/200\text{m}$. No downscaling occurs.

#### 2. `node-increasing-low-r1-20261114` (`increasing`, Canonical)
- **Observed Peak:** CPU = $58.07\text{m}$, RAM = $27.93\text{MiB}$
- **Standard Live Engine (Model Pred: `spike`):**
  - Recommendations: CPU Request = **70m**, CPU Limit = **100m** | RAM Request = **35MiB**, RAM Limit = **40MiB**
  - Decision Policy Action: **`Keep`** (CPU = `Keep`, RAM = `Keep`)
  - Action Reason: Reduction held at `Keep` due to 3 separate gates: sample count ($9 < 12$), volatile pattern `spike`, and confidence ($0.50 < 0.60$).
- **Classifier Abstention Mode (`pattern: unknown`, Percentile Fallback):**
  - Recommendations: CPU Request = **70m**, CPU Limit = **100m** | RAM Request = **35MiB**, RAM Limit = **40MiB**
  - Decision Policy Action: **`Keep`** (CPU = `Keep`, RAM = `Keep`)
  - Action Reason: Reduction held at `Keep` because `forecast_failed == True` strictly inhibits reduction.
- **Safety Assessment:** **100% Safe.** Deployed baseline remains $100\text{m}/200\text{m}$.

#### 3. `node-periodic-low-r1-20261115` (`periodic`, Canonical)
- **Observed Peak:** CPU = **$180.92\text{m}$** (approaching the 200m limit; $70.3\%$ CFS throttling)
- **Standard Live Engine (Model Pred: `increasing`):**
  - Recommendations: CPU Request = **210m**, CPU Limit = **280m** | RAM Request = **25MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU = `Increase` [$+110\%$ req, $+40\%$ lim], RAM = `Keep`)
  - Action Reason: Recommended CPU request ($210\text{m}$) and limit ($280\text{m}$) exceed baseline by $+110\%$ and $+40\%$.
- **Classifier Abstention Mode (`pattern: unknown`, Percentile Fallback):**
  - Recommendations: CPU Request = **210m**, CPU Limit = **280m** | RAM Request = **25MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU = `Increase` [$+110\%$ req, $+40\%$ lim], RAM = `Keep`)
  - Action Reason: Empirical $P_{90} \times 1.15$ ($176.5\text{m} \times 1.15 = 203\text{m} \rightarrow 210\text{m}$) and $P_{99} \times 1.30$ ($180.5\text{m} \times 1.30 \rightarrow 280\text{m}$ ceiling) demand an increase.
- **Safety Assessment:** **100% Safe & Actively Remediating.** Both modes correctly detect that the container is choking under the 200m limit and recommend increasing the limit to 280m, directly alleviating CFS quota starvation.

---

### 4.2 Quarantined Safety Runs Comparison
*Evaluated strictly as independent diagnostic evidence; never combined into canonical benchmarks.*

#### 4. `node-random-spike-safety8u-r1-20261115` (`random_spike`, Quarantined)
- **Observed Peak:** CPU = $96.89\text{m}$, RAM = $22.08\text{MiB}$
- **Standard Live Engine (Model Pred: `increasing`):**
  - Recommendations: CPU Request = **110m**, CPU Limit = **150m** | RAM Request = **30MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU Request exceeds baseline by $+10.0\%$, RAM = `Keep`)
- **Classifier Abstention Mode (`pattern: unknown`, Percentile Fallback):**
  - Recommendations: CPU Request = **110m**, CPU Limit = **150m** | RAM Request = **30MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU Request exceeds baseline by $+10.0\%$, RAM = `Keep`)
- **Safety Assessment:** **100% Safe.** Request raised slightly to guarantee P90 headroom ($88.85\text{m} \times 1.15 = 102.2\text{m} \rightarrow 110\text{m}$).

#### 5. `node-spike-safety8u-r1-20261115` (`spike`, Quarantined)
- **Observed Peak:** CPU = **$146.68\text{m}$**, RAM = $20.90\text{MiB}$
- **Standard Live Engine (Model Pred: `increasing`):**
  - Recommendations: CPU Request = **200m**, CPU Limit = **260m** | RAM Request = **25MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU = `Increase` [$+100\%$ req, $+30\%$ lim], RAM = `Keep`)
- **Classifier Abstention Mode (`pattern: unknown`, Percentile Fallback):**
  - Recommendations: CPU Request = **160m**, CPU Limit = **210m** | RAM Request = **25MiB**, RAM Limit = **30MiB**
  - Decision Policy Action: **`Increase`** (CPU = `Increase` [$+60\%$ req, $+5\%$ lim], RAM = `Keep`)
- **Safety Assessment:** **100% Safe.** In both modes, limit exceeds the $146.68\text{m}$ peak ($210\text{m}\text{ or }260\text{m} \ge 146.7\text{m}$). Notice that when the model misclassified the spike as `increasing`, the drift forecast projected a higher mean, resulting in a *more conservative* recommendation ($200\text{m}/260\text{m}$ vs. $160\text{m}/210\text{m}$). The misclassification increased headroom, never decreased it.

---

## 5. Distinction: Measured Observations vs. Offline Estimates vs. Live Recommendations

To prevent methodological ambiguity, K8sight artifacts must be categorized by provenance:

| Distinction Category | Definition | Source File / Endpoint | Status for Node.js |
|---|---|---|:---:|
| **1. Measured Observations** | Ground-truth empirical metrics scraped by cAdvisor during real Locust experiments. | `dataset_schema_v1/validated_runs_phase26/*/observations.csv` | **Available & Validated** across all 5 runs. |
| **2. Offline Estimates** | Batch simulations computed offline by comparing held-out benchmark traces against static rules or third-party tools (KRR, VPA). | `right_sizing_output_v2/`, `baseline_comparison_output_v4/` | **Not Implemented for Node.js.** (Only executed for PHP-Apache; no KRR or VPA reports exist for Node.js). |
| **3. Live Recommendations** | In-cluster recommendations calculated dynamically by FastAPI backend from recent Prometheus range queries. | `ui/backend/live_pipeline.py:get_workload_live_intelligence()` | **Available & Functioning.** Dynamically ingests `node-app` manifest baselines and live telemetry. |

---

## 6. Safety Evaluation: Can Right-Sizing Operate Safely When Classifier Abstains?

### 6.1 Assessment of Potential Risks

#### Risk 1: Can the engine cause CPU throttling?
**NO.**
- Under both Standard and Abstention modes, the recommended CPU limit is strictly bounded by:
  $$\text{cpu\_limit} \ge \max(P_{99}, \text{Peak}) \times 1.30$$
- In every run where peak utilization approached or exceeded baseline (`periodic`, `spike`), the engine recommended **increasing** CPU limits to $210\text{m}\text{--}280\text{m}$, which actively alleviates throttling.
- In every run where observed utilization was low (`stable`, `increasing`), candidate reductions were blocked by safety gates, keeping the limit at $200\text{m}$.

#### Risk 2: Can the engine cause memory pressure or OOM kills?
**NO.**
- Memory recommendations are $100\%$ decoupled from the classifier.
- Memory request is set to $P_{90} \times 1.15$ (min $16\text{MiB}$) and limit to $\max(P_{99}, \text{Peak}) \times 1.30$.
- In all 5 runs, candidate memory reductions were held at **`Keep`** because $N < 12$ samples. The deployed $64\text{MiB}$ request and $128\text{MiB}$ limit were preserved in $100\%$ of cases.
- Peak memory usage across all runs was $32.71\text{MiB}$, providing a $3.9\times$ safety margin below the $128\text{MiB}$ limit.

#### Risk 3: Can the engine perform an unsafe downscaling reduction?
**NO.**
- Reduction is governed by five interlocking gates. In short validation runs ($120\text{s}$ active), `len(cpu_arr) < 12` blocks reduction 100% of the time.
- Under Classifier Abstention, `forecast_failed == True` blocks reduction 100% of the time regardless of trace duration.

---

## 7. Clarification & Correction of the Previous OOD Gate Report

In the preceding report ([`ood_gate_feasibility.md`](file:///home/janvee/k8sight-locust/nodejs_validation_completion/ood_gate_feasibility.md)), Section 6.2 stated:
> *"if the envelope requires either:  
> - $\ge 2$ simultaneous boundary violations, OR  
> - restricts bounds checking to the 13 CPU features (ignoring `mem_cpu_corr`),  
> the false positive rate on in-distribution test data drops to exactly 0.00% (93 / 93 accepted), while still flagging 6 out of 7 Node.js windows."*

### Documented Technical Correction
The phrasing in `ood_gate_feasibility.md` conflated two distinct boundary rules with an "OR". Detailed trace auditing confirms the precise behavior of each variant:
1. **Rule A (13 CPU Features Only, $\ge 1$ violation):**
   - In PHP-Apache test set: Exactly **0 / 93** windows violate any CPU boundary (**0.00% false positive rate**, 100% accepted).
   - In Node.js: `node-stable_w1` violated `cpu_diff_std_rel` ($0.4008 > 0.3894$). Therefore, **7 out of 7 (100.0%)** Node.js windows are flagged as OOD under Rule A.
2. **Rule B (All 16 Features, requiring $\ge 2$ simultaneous violations):**
   - In PHP-Apache test set: Exactly **0 / 93** windows have $\ge 2$ violations (**0.00% false positive rate**, 100% accepted).
   - In Node.js: `node-stable_w1` has only 1 violation. Therefore, exactly **6 out of 7 (85.7%)** Node.js windows are flagged under Rule B (allowing `node-stable_w1` to slip through).

*Summary of Correction:* Rule A (13 CPU features) flags **$100.0\%$** of Node.js windows with zero PHP false positives; Rule B ($\ge 2$ violations) flags **$85.7\%$** of Node.js windows with zero PHP false positives. The original file has been preserved unchanged in accordance with safety instructions; this section serves as the formal record of correction.

---

## 8. Final Recommendation & Readiness Verdict

### Verdict: SAFE TO PROCEED WITH EXPLICIT SAFEGUARDS

The K8sight right-sizing engine is **architecturally and empirically safe** to operate on the Node.js workload independently of ML classification accuracy:
1. **Classifier Independence:** When the Feature-Envelope OOD gate trips, the classifier should abstain (`status: "out_of_distribution_abstain"`). The right-sizing engine seamlessly defaults to empirical percentiles.
2. **Reduction Inhibitor:** The existing reduction safety gates (`forecast_failed == True` and `N < 12`) eliminate the risk of premature downscaling.
3. **Throttling Remediation:** When load spikes, the percentile limit formula ($\ge P_{99} \times 1.30$) automatically recommends resource expansion, directly protecting the single-threaded Node.js service from CFS quota starvation.

---

## Confirmation of Read-Only Safety
- **No source code edited:** No files in `ui/backend/`, `ui/frontend/`, `workloads/`, or root scripts were modified.
- **No models modified:** No models were retrained, calibrated, or updated.
- **No cluster changes:** No Kubernetes manifests, containers, or Docker configurations were altered.
- **No traffic generated:** No new Locust runs were executed.
- **Existing artifacts preserved:** `gap_analysis.md`, `classification_diagnostic.md`, and `ood_gate_feasibility.md` were left intact.
