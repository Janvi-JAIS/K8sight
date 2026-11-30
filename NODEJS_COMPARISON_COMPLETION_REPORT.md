# K8sight — Node.js Multi-Baseline Comparison Completion Report

**Document Date:** 2026-11-27  
**Target Workload:** `validation` / `node-app` / container `node-server`  
**Reference Workload:** `default` / `php-apache` / container `hpa-example`  
**Author:** Antigravity Autonomous Agent  
**Status:** **`100% COMPLETE & VERIFIED`**

---

## 1. Executive Summary

This report documents the completion of the Node.js multi-baseline comparison in K8sight. Previously, the Node.js workload (`validation/node-app/node-server`) displayed only 2 of the 4 sizing comparison systems (Static Baseline and K8sight Live Pipeline), with Kubernetes VPA and Robusta KRR showing as `unavailable` due to the absence of an in-cluster VPA object and a namespace-specific KRR scan report.

Without modifying application code, right-sizing formulas, or frontend logic, and without running Locust benchmarks or retraining models:
1. An in-cluster VerticalPodAutoscaler (`node-app-vpa`) was created and applied with `updateMode: Off`.
2. A genuine Robusta KRR scan was executed targeting namespace `validation` using the local KRR container connected to the live Prometheus instance.
3. The existing 4-way comparison backend pipeline (`/api/rightsizing/baselines`) and frontend UI now display all four systems with full fidelity, genuine metrics, transparent evaluation badges, and strict safety enforcement.
4. A full regression verification confirmed that the PHP-Apache reference workload baseline and comparison data remain 100% unchanged.

---

## 2. Multi-Baseline Comparison Matrix

### Node.js Workload (`validation/node-app/node-server`)

| System | Available | Evaluation Mode | CPU Request | CPU Limit | Memory Request | Memory Limit | Action / Recommendation |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **1. Static Baseline** | **Yes** | Deployed reference specification | `100.0m` | `200.0m` | `64.0Mi` | `128.0Mi` | Reference deployed spec |
| **2. Kubernetes VPA** | **Yes** | In-cluster recommendation (`updateMode: Off`) | `25.0m` | *Not provided* | `250.0Mi` | *Not provided* | In-cluster VPA Target |
| **3. Robusta KRR** | **Yes** | Offline container scan report (`SimpleStrategy`) | `10.0m` | *Not provided* | `100.0Mi` | `100.0Mi` | Current scan (`<5 min old`) |
| **4. K8sight Engine** | **Yes** | Live ML Pipeline (10m window, 15s step) | `10.0m` | `20.0m` | `45.0Mi` | `55.0Mi` | **`Keep`** (Candidate: `Reduce`, Advisory Only) |

*Safety Note:* K8sight autonomously detected `validation_status: "unvalidated_workload_type"` and enforced the cross-workload ML restriction: candidate resource reductions are advisory-only, preventing unauthorized resource downscaling while maintaining full sizing visibility.

---

## 3. Implementation Details

### 3.1 Kubernetes VPA Integration

- **Manifest Created:** [workloads/node-app/vpa.yaml](file:///home/janvee/k8sight-locust/workloads/node-app/vpa.yaml)
- **Target Workload:** `apps/v1/Deployment/node-app` in namespace `validation`
- **Target Container:** `node-server`
- **Update Policy:** `updateMode: Off` (strictly non-mutating; pod template and running pods were untouched)
- **Controlled Resources:** `["cpu", "memory"]`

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

**Cluster Status Verification:**
```bash
kubectl get vpa node-app-vpa -n validation -o yaml
```
- Condition `RecommendationProvided: True`
- `target.cpu: 25m`
- `target.memory: 250Mi`
- `lowerBound.cpu: 25m`, `lowerBound.memory: 250Mi`
- `upperBound.cpu: 120m`, `upperBound.memory: 389.6Mi`
- `uncappedTarget.cpu: 25m`, `uncappedTarget.memory: 250Mi`

---

### 3.2 Robusta KRR Scan Execution

- **Scan Engine:** Docker image `us-central1-docker.pkg.dev/genuine-flight-317411/devel/krr:v1.29.0`
- **Execution Command:**
  ```bash
  python krr.py simple \
    --namespace validation \
    --prometheus-url http://host.docker.internal:9090 \
    --formatter json \
    --fileoutput /reports/krr-live-scan-validation-20261126T211133Z.json
  ```
- **Output Report:** `reports/krr/krr-live-scan-validation-20261126T211133Z.json`
- **Prometheus Status:** Successfully connected to `http://host.docker.internal:9090`
- **KRR Findings for `validation/node-app/node-server`:**
  - `requests.cpu`: `0.01` cores (`10m`)
  - `requests.memory`: `104857600.0` bytes (`100Mi`)
  - `limits.cpu`: `null` (*Not provided by SimpleStrategy to prevent CFS throttling*)
  - `limits.memory`: `104857600.0` bytes (`100Mi`)
- **Report Provenance:** Freshness recognized as `current` (`report_age_seconds: 266`, `is_historical: false`).

---

### 3.3 Backend API Verification (`/api/rightsizing/baselines`)

The comparison pipeline endpoint was queried:
```bash
curl -s 'http://localhost:8000/api/rightsizing/baselines?namespace=validation&deployment=node-app&container=node-server'
```

Key response fields verified:
- `available`: `true`
- `validation_status`: `"unvalidated_workload_type"`
- `deployed_manifest_baseline.available`: `true` (`100.0m/200.0m`, `64.0Mi/128.0Mi`)
- `vpa.available`: `true` (`vpa_name: "node-app-vpa"`, `cpu_request_mc: 25.0`, `mem_request_mib: 250.0`, `update_mode: "Off"`)
- `krr.available`: `true` (`source_report: "krr-live-scan-validation-20261126T211133Z.json"`, `cpu_request_mc: 10.0`, `mem_request_mib: 100.0`, `mem_limit_mib: 100.0`)
- `k8sight_recommendation.available`: `true` (`action: "Keep"`, `recommended: {cpu_request_mc: 10, cpu_limit_mc: 20, memory_request_mib: 45, memory_limit_mib: 55}`)
- `total_deployment_allocation`: correctly scales per-container values by `1` replica.

---

## 4. PHP-Apache Reference Workload Regression Check

A strict regression verification was conducted for the reference workload `default/php-apache/hpa-example` to ensure no changes were introduced.

### PHP-Apache Multi-Baseline Status

| System | Available | Evaluation Mode | CPU Request | CPU Limit | Memory Request | Memory Limit | Action / Recommendation |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **1. Static Baseline** | **Yes** | Deployed reference specification | `200.0m` | `500.0m` | `64.0Mi` | `128.0Mi` | Reference deployed spec |
| **2. Kubernetes VPA** | **Yes** | In-cluster recommendation (`updateMode: Off`) | `25.0m` | *Not provided* | `250.0Mi` | *Not provided* | In-cluster VPA Target |
| **3. Robusta KRR** | **Yes** | Offline container scan report (`SimpleStrategy`) | `10.0m` | *Not provided* | `100.0Mi` | `100.0Mi` | `krr-live-scan-20261027T105759Z.json` (30 days ago, stale) |
| **4. K8sight Engine** | **Yes** | Live ML Pipeline (10m window, 15s step) | `10.0m` | `20.0m` | `16.0Mi` | `16.0Mi` | **`Reduce`** (Authorized, reference benchmark validated) |

**Confirmation:**
- Source KRR report remains the historical October 27 scan (`krr-live-scan-20261027T105759Z.json`).
- Action remains authorized **`Reduce`** (`reduction_advisory_only: false`).
- All 9 checks in `test_phase25_step2_comparison.py` passed with zero errors.

---

## 5. Automated Verification Test Results

Two automated test suites were executed against the live cluster and backend services:

### 1. Backend Comparison Integration (`test_phase25_step2_comparison.py`)
```text
==================================================================
K8sight Phase 2.5 Step 2: Backend Comparison Integration Test Suite
==================================================================
--- Test 1: Historical PHP-Apache Comparison Preservation --- [PASS]
--- Test 2: Deployed Manifest Baseline Retrieval --- [PASS]
--- Test 3: K8sight Recommendation Matches Selected Container --- [PASS]
--- Test 4: VPA Integration (Live and Controlled Fixtures) --- [PASS]
--- Test 5: Robusta KRR Integration (Live Reports & Controlled Fixtures) --- [PASS]
--- Test 6: Missing VPA/KRR Returns Unavailable with Clear Reasons --- [PASS]
--- Test 7: Namespace / Container Mismatch Rejection --- [PASS]
--- Test 8: Separation of Per-Container Sizing and Total Deployment Allocation --- [PASS]
--- Test 9: Stage 1 and Step 1 Regression Checks --- [PASS]
==================================================================
ALL STEP 2 COMPARISON VERIFICATION CHECKS PASSED!
==================================================================
```

### 2. Safety Enforcement & Governance (`test_safety_corrections.py`)
```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
collected 6 items

test_safety_corrections.py ......                                        [100%]
============================== 6 passed in 17.22s ==============================
```

---

## 6. Repository Integrity & Modified Artifacts

- **Files Created:**
  - `workloads/node-app/vpa.yaml` (VPA manifest with `updateMode: Off`)
  - `reports/krr/krr-live-scan-validation-20261126T211133Z.json` (Robusta KRR live report for validation namespace)
  - `NODEJS_COMPARISON_COMPLETION_REPORT.md` (this report)
- **Files Modified:** None.
- **Application Code & ML Models:** Zero modifications to `right_sizing_engine.py`, `comparison_pipeline.py`, trained models, or datasets.
- **Cluster State:**
  - No pods or deployments restarted or modified.
  - Zero disruption to running workloads.

---

## 7. Conclusion

The Node.js multi-baseline comparison in K8sight is **fully operational and verified**. Both PHP-Apache (reference workload) and Node.js (validation workload) now feature genuine, evidence-backed recommendations across all four sizing methodologies: Static Baseline, Kubernetes VPA, Robusta KRR, and K8sight Live Pipeline.
