# K8sight — Node.js Multi-Baseline Comparison Gap Check

**Document:** `NODEJS_COMPARISON_GAP_CHECK.md`  
**Status:** READ-ONLY INSPECTION REPORT (Awaiting User Approval Before Execution)  
**Date:** November 27, 2026  
**Auditor / Architect:** Antigravity (Google DeepMind)  
**Target Workload:** `validation/node-app` (Container: `node-server`)  
**Reference Workload (Preserved):** `default/php-apache` (Container: `hpa-example`)

---

## 1. Executive Summary & Objective

The objective is to complete the existing Node.js Comparison page functionality in K8sight so that `validation/node-app` provides the **same four comparison systems already displayed for PHP-Apache**:

1. **Static Baseline:** Configured deployed specification (`100m` request / `200m` limit CPU, `64Mi` request / `128Mi` limit RAM).
2. **Kubernetes VPA:** Genuine in-cluster VerticalPodAutoscaler recommendation.
3. **Robusta KRR:** Genuine offline Robusta KRR container scan report recommendation.
4. **K8sight:** Live conservative envelope recommendation (`Keep` with advisory candidate reduction).

### Key Architectural Finding
**The backend API data mapping and frontend UI rendering are already 100% implemented, generalized, and operational for all four systems.**  
Zero modifications to backend application code (`comparison_pipeline.py`, `main.py`) or frontend UI code (`ComparisonPage.jsx`) are required.

The missing comparison values for Node.js are caused strictly by the **absence of two external artifacts**:
1. An in-cluster `VerticalPodAutoscaler` object targeting `validation/node-app`.
2. A Robusta KRR scan report JSON file in `reports/krr/` containing a scan for `validation/Deployment/node-app`.

---

## 2. Already Implemented Components

The comparison subsystem was audited across backend pipelines and frontend components:

```
+----------------------------------------------------------------------------------------------------+
|                                    ALREADY IMPLEMENTED SUBSYSTEMS                                  |
+----------------------+--------------------+--------------------------------------------------------+
| Subsystem            | Source Location    | Implementation Status & Capabilities                   |
+----------------------+--------------------+--------------------------------------------------------+
| 1. Static Baseline   | comparison_pipeline| get_deployed_manifest_baseline() dynamically extracts   |
|    Pipeline          | .py (lines 535-560)| requests/limits from PodTemplateSpec for any workload. |
|                      |                    | Verified: Node.js extracts 100m/200m, 64Mi/128Mi.      |
+----------------------+--------------------+--------------------------------------------------------+
| 2. K8sight Live      | comparison_pipeline| get_workload_live_intelligence() dynamically extracts  |
|    Pipeline          | .py (lines 705-728)| Prometheus telemetry, calculates dynamic headroom      |
|                      |                    | envelope, and surfaces Keep with advisory tag.         |
+----------------------+--------------------+--------------------------------------------------------+
| 3. Kubernetes VPA    | comparison_pipeline| get_vpa_recommendation() runs kubectl get vpa -o json, |
|    Ingestion Engine  | .py (lines 84-231) | matches targetRef.name == deployment, extracts target  |
|                      |                    | and bounds, and converts cores/bytes to m/MiB.         |
+----------------------+--------------------+--------------------------------------------------------+
| 4. Robusta KRR       | comparison_pipeline| get_krr_recommendation() searches reports/krr/*.json,  |
|    Ingestion Engine  | .py (lines 360-530)| matches deployment & container, parses timestamps,     |
|                      |                    | evaluates freshness (current/aging/stale), and converts|
|                      |                    | cores/bytes to m/MiB.                                  |
+----------------------+--------------------+--------------------------------------------------------+
| 5. Comparison REST   | main.py            | @app.get("/api/rightsizing/baselines") delegates to    |
|    Endpoint          | (lines 1519-1660)  | comparison_pipeline.get_workload_comparison() when     |
|                      |                    | namespace and deployment parameters are passed.        |
+----------------------+--------------------+--------------------------------------------------------+
| 6. Frontend 4-Way    | ComparisonPage.jsx | Dynamically iterates systems array, renders 4 distinct |
|    UI Cards & Charts | (lines 330-780)    | cards, computes delta % vs static, renders CPU/RAM     |
|                      |                    | comparison bar charts, and deployment totals.          |
+----------------------+--------------------+--------------------------------------------------------+
```

---

## 3. Exact Missing Components

| Missing Component | Why It Is Missing | Consequence on Comparison Page |
| :--- | :--- | :--- |
| **1. Node.js VPA Object (`vpa.yaml`)** | `workloads/node-app/node-app.yaml` only provisions Namespace, ConfigMap, Deployment, and Service. No VPA CRD was ever authored for Node.js. | VPA card displays `Unavailable`: *"No VerticalPodAutoscaler object found targeting Deployment 'node-app' in namespace 'validation'."* |
| **2. Node.js KRR Report (`krr-validation-*.json`)** | All 8 existing JSON reports in `reports/krr/` were executed in October 2026 specifically against the `default` namespace before `validation/node-app` existed. | KRR card displays `Unavailable`: *"No Robusta KRR scan report found for workload 'node-app' (container 'node-server') in namespace 'validation'."* |
| **3. Robusta KRR CLI Tooling** | `robusta-krr` is not installed in the active virtual environment (`.venv`). | KRR scan cannot be executed until `robusta-krr` is installed or invoked via container. |

---

## 4. Exact Files and Functions Involved

### Backend Architecture
- **[ui/backend/comparison_pipeline.py](file://wsl.localhost/Ubuntu/home/janvee/k8sight-locust/ui/backend/comparison_pipeline.py):**
  - `get_vpa_recommendation()` (lines 84–231): Automatically queries `kubectl get vpa -n validation -o json`. Requires no code modification.
  - `get_krr_recommendation()` (lines 360–530): Automatically searches `reports/krr/*.json` for scans matching `namespace="validation"`, `name="node-app"`, `container="node-server"`. Requires no code modification.
  - `get_deployed_manifest_baseline()` (lines 535–560): Automatically extracts deployed manifest baseline. Requires no code modification.
  - `get_workload_comparison()` (lines 665–913): Assembles systems array and computes total deployment allocations. Requires no code modification.
- **[ui/backend/main.py](file://wsl.localhost/Ubuntu/home/janvee/k8sight-locust/ui/backend/main.py):**
  - `rightsizing_baselines()` (lines 1519–1660): Serves `/api/rightsizing/baselines`. Fully operational.

### Frontend Architecture
- **[ui/frontend/src/pages/ComparisonPage.jsx](file://wsl.localhost/Ubuntu/home/janvee/k8sight-locust/ui/frontend/src/pages/ComparisonPage.jsx):**
  - `systems.map()` (lines 330–458): Renders cards for `static`, `vpa`, `krr`, and `k8sight`. Handles available and unavailable states cleanly.
  - `renderCpuChart()` & `renderMemChart()` (lines 520–780): Automatically includes any system where `available === true` and values are non-null.

### Kubernetes Manifests & Artifacts
- **[workloads/node-app/vpa.yaml](file://wsl.localhost/Ubuntu/home/janvee/k8sight-locust/workloads/node-app/vpa.yaml):** Missing manifest to be authored.
- **`reports/krr/krr-validation-node-app-<timestamp>.json`:** Missing scan archive to be generated.

---

## 5. Can Node.js K8sight Recommendations Be Compared Fairly with VPA and KRR?

**YES.** The recommendations can be compared fairly, provided their differing sizing philosophies are explicitly acknowledged (which K8sight's UI already does):

```
+----------------------------------------------------------------------------------------------------+
|                                    SIZING PHILOSOPHY COMPARISON                                    |
+------------------+-----------------------+-----------------------+---------------------------------+
| Dimension        | Kubernetes VPA        | Robusta KRR (Simple)  | K8sight Live Envelope           |
+------------------+-----------------------+-----------------------+---------------------------------+
| Observation      | Exponential decay over| Historical Prometheus | Sliding window (10 min) +       |
| Window           | multiple days (8d)    | range (e.g. 15m - 1h) | 60s walk-forward forecast       |
+------------------+-----------------------+-----------------------+---------------------------------+
| CPU Request      | Historical target     | P95 with 10m minimum  | max(P90, Forecast Mean) * 1.15  |
+------------------+-----------------------+-----------------------+---------------------------------+
| CPU Limit        | Not provided (unset)  | Not provided (unset   | max(P99, Forecast Max) * 1.30   |
|                  | to avoid CFS clipping | to avoid CFS clipping)| with limit-exceedance guard     |
+------------------+-----------------------+-----------------------+---------------------------------+
| Memory Request   | Historical target     | Peak + 15% clamped    | P90 * 1.15                      |
|                  |                       | to 100Mi minimum      |                                 |
+------------------+-----------------------+-----------------------+---------------------------------+
| Memory Limit     | Not provided (unset)  | Equal to request      | max(P99, Peak) * 1.30           |
|                  |                       | (100Mi clamped)       |                                 |
+------------------+-----------------------+-----------------------+---------------------------------+
| Policy Action    | Direct mutation or Off| Offline reporting only| Gated Keep / Reduce / Increase  |
+------------------+-----------------------+-----------------------+---------------------------------+
```

- **Fairness Assessment:** The four systems evaluate the same underlying container under identical cluster conditions.
- **Caveat Already Displayed in UI:** The Comparison page footer explicitly states:
  > *"Cross-tool recommendation comparison across distinct sizing philosophies. Static Baseline reflects the configured PodTemplateSpec. VPA targets idle-discounted observation windows without limits. Robusta KRR applies P95/max heuristics via SimpleStrategy. K8sight computes a conservative maximum envelope driven by ML classification and 60s CPU forecasting."*

---

## 6. Can This Task Be Completed Without New Locust Benchmark Runs?

**YES, 100% CAN BE COMPLETED WITHOUT NEW LOCUST RUNS.**

### Grounded Technical Evidence:
1. **Node.js Deployment is Active and Continuous:** `validation/node-app` has been running continuously in the cluster for 14 days.
2. **Prometheus Telemetry Exists Right Now:** Prometheus is healthy at `http://localhost:9090` and continuously collects `container_cpu_usage_seconds_total` and `container_memory_working_set_bytes` for `validation/node-app`.
3. **KRR Evaluates Existing Prometheus Telemetry:** Robusta KRR does not require an active load generator; it queries Prometheus historical timeseries (`rate(...)` over 15m–1h).
4. **VPA Recommender is Running Right Now:** Pod `k8sight-vpa-vertical-pod-autoscaler-recommender` is running in `kube-system`. When `node-app-vpa` is created, the recommender queries metrics-server/Prometheus and produces recommendations within minutes.
5. **K8sight Live Recommendation is Active Right Now:** The live pipeline already successfully computes live sizing (`10m/20m` CPU, `25Mi/25Mi` RAM).

Therefore, **no synthetic Locust traffic needs to be generated** to achieve genuine 4-way comparison parity.

---

## 7. Minimum Required Implementation Steps (Proposed Execution)

Once approved, the implementation requires only 4 lightweight operational steps with **zero code modifications**:

### Step 1: Author Node.js VPA Manifest
Create [workloads/node-app/vpa.yaml](file://wsl.localhost/Ubuntu/home/janvee/k8sight-locust/workloads/node-app/vpa.yaml):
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
      controlledResources: ["cpu", "memory"]
```

### Step 2: Apply VPA Manifest to Cluster
```bash
kubectl apply -f workloads/node-app/vpa.yaml
```
Verify that `kubectl get vpa -n validation` reports `RecommendationProvided: True`.

### Step 3: Install Robusta KRR in Local Virtual Environment
Install `robusta-krr` cleanly into `.venv`:
```bash
.venv/bin/pip install robusta-krr
```

### Step 4: Execute Genuine KRR Scan on Validation Namespace
Run KRR targeting the `validation` namespace against the local Prometheus instance and store the JSON output in `reports/krr/`:
```bash
.venv/bin/python -m krr simple \
  --namespace validation \
  --prometheus-url http://localhost:9090 \
  --format json > reports/krr/krr-live-scan-validation-$(date +%Y%m%dT%H%M%SZ).json
```

---

## 8. Verification Protocol (Post-Implementation)

1. **API Verification:**
   Query `/api/rightsizing/baselines?namespace=validation&deployment=node-app&container=node-server` and verify:
   - `vpa.available == true` with non-null `cpu_request_mc` and `mem_request_mib`.
   - `krr.available == true` with non-null `cpu_request_mc` and `mem_request_mib`.
   - `per_container_comparison.systems` has 4 available systems.
2. **Regression Check:**
   Query `/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example` and confirm PHP-Apache values remain 100% unchanged.
3. **Frontend UI Smoke Test:**
   Navigate to `/comparison` in the browser, select **Node.js**, and verify:
   - Static Baseline card displays `100m/200m` CPU, `64Mi/128Mi` RAM.
   - Kubernetes VPA card displays genuine VPA recommendation (e.g. `25m` CPU / `250Mi` RAM).
   - Robusta KRR card displays genuine KRR recommendation (e.g. `10m` CPU / `100Mi` RAM) with `Scan: just now`.
   - K8sight card displays live ML recommendation (`10m/20m` CPU, `25Mi/25Mi` RAM).
   - CPU and Memory comparison bar charts render all 4 tools.
4. **Automated Regression Suite:**
   Run `.venv/bin/pytest experiment_kit/tests/` to verify all 107 tests continue to pass.

---

## 9. Prerequisites and Risks

| Prerequisite / Risk | Level | Mitigation |
| :--- | :---: | :--- |
| **VPA Recommender Latency** | Low | VPA recommender polls metrics-server every 1 minute. Status typically populates within 60–120 seconds. |
| **KRR Python Dependencies** | Low | Installing `robusta-krr` into `.venv` prevents system-wide contamination. If any package conflict arises, pip will reject it cleanly. |
| **PHP-Apache Reference Isolation** | None | PHP-Apache manifests, VPA objects, and October 2026 KRR scan files are strictly untouched. |
| **Cluster Reset / Interruption** | None | Applying a VPA in `updateMode: Off` cannot evict, restart, or alter running pods. |

---

## 10. Conclusion

Completing Node.js Comparison does **not** require code refactoring, frontend changes, or new Locust benchmarks. It requires only provisioning the missing in-cluster `vpa.yaml` and generating a genuine KRR scan report for `validation/node-app`.

*Awaiting user approval before proceeding to implementation.*
