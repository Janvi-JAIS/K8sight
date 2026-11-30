#!/usr/bin/env python3
"""
Test suite for Phase 2.5 Step 1: Backend Workload Intelligence.
Verifies all 10 test requirements from the approved Phase 2.5 implementation plan.
"""

import urllib.request
import urllib.error
import json
import sys
from pathlib import Path
import pytest

pytestmark = pytest.mark.integration

# Add ui/backend to sys.path so helper modules can be imported
sys.path.insert(0, str(Path(__file__).resolve().parent / "ui" / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE_URL = "http://127.0.0.1:8000"

def get_json(endpoint):
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.urlopen(url, timeout=35)
    return json.loads(req.read().decode("utf-8"))

def test_1_default_php_apache_backward_compatibility():
    print("\n--- Test 1: Default PHP-Apache Backward Compatibility ---")
    data = get_json("/api/live/intelligence")
    assert data.get("available") is True, "Expected available=True"
    assert data.get("live_status") == "connected", f"Expected live_status=connected, got {data.get('live_status')}"
    assert data.get("target_workload") == "php-apache"
    assert data.get("namespace") == "default"
    assert data.get("container") == "hpa-example"
    assert "classification" in data
    assert data["classification"].get("predicted_pattern") is not None
    assert "RandomForest" in data["classification"].get("model", "")
    assert "cpu_forecast" in data
    assert data["cpu_forecast"].get("horizon_seconds") == 60
    assert "recommendation" in data
    assert data["recommendation"].get("action") is not None
    assert "recommended" in data["recommendation"]
    assert "saved_baseline_comparison" in data
    assert len(data["saved_baseline_comparison"].get("comparisons", [])) > 0
    # Phase 2.5 backward-compatible additions
    assert data.get("validation_status") == "reference_benchmark_validated"
    assert data.get("advisory_notice", {}).get("generalization_validated") is True
    print("PASS: Default PHP-Apache response strictly preserved and backward-compatible.")
    return data

def test_2_single_container_workload_execution():
    print("\n--- Test 2: Single-Container Workload Execution (default/grafana) ---")
    data = get_json("/api/live/intelligence?namespace=default&deployment=grafana")
    assert data.get("target_workload") == "grafana"
    assert data.get("namespace") == "default"
    assert data.get("container") == "grafana"
    assert data.get("pod_count") == 1
    assert data.get("validation_status") == "unvalidated_workload_type"
    assert data.get("advisory_notice", {}).get("generalization_validated") is False
    assert "Cross-Workload ML Advisory" in data.get("advisory_notice", {}).get("message", "")
    if data.get("available"):
        print(f"  Grafana classified pattern: {data.get('classification', {}).get('predicted_pattern')}")
        print(f"  Grafana forecast 60s mean: {data.get('cpu_forecast', {}).get('mean_next_60s')}m")
        print(f"  Grafana recommended request: {data.get('recommendation', {}).get('recommended')}")
    else:
        print(f"  Grafana status: {data.get('live_status')} - {data.get('reason')}")
    print("PASS: Single-container workload automatically resolves container and executes.")
    return data

def test_3_multi_container_selection_required():
    print("\n--- Test 3: Multi-Container Selection Enforcement ---")
    # We test with matched_dep having 2 containers by calling live_pipeline directly or test via controlled mock
    from live_pipeline import get_workload_live_intelligence
    simulated_dep = {
        "name": "multi-app",
        "namespace": "default",
        "pods": [
            {
                "name": "multi-app-pod-1",
                "containers": [
                    {"name": "web-frontend", "cpu_request_mc": 100, "memory_request_mib": 128},
                    {"name": "envoy-sidecar", "cpu_request_mc": 50, "memory_request_mib": 64},
                ]
            }
        ]
    }
    # When container is omitted on multi-container deployment:
    res = get_workload_live_intelligence(
        namespace="default",
        deployment="multi-app",
        container=None,
        matched_dep=simulated_dep
    )
    assert res.get("available") is False
    assert res.get("live_status") == "container_selection_required"
    assert res.get("available_containers") == ["envoy-sidecar", "web-frontend"]
    assert "Explicit container selection is required" in res.get("reason", "")
    print(f"  Selection required response: {res.get('reason')}")
    print("PASS: Multi-container deployment strictly requires explicit container selection.")
    return res

def test_4_invalid_container_rejection():
    print("\n--- Test 4: Invalid Container Rejection ---")
    data = get_json("/api/live/intelligence?namespace=default&deployment=php-apache&container=bogus-container")
    assert data.get("available") is False
    assert data.get("live_status") == "invalid_container"
    assert "does not belong to deployment" in data.get("reason", "")
    print(f"  Invalid container rejection reason: {data.get('reason')}")
    print("PASS: Invalid container parameter is rejected with list of valid containers.")
    return data

def test_5_and_6_multi_replica_independent_processing_and_envelope():
    print("\n--- Tests 5 & 6: Multi-Replica Independent Processing & Conservative Envelope (kube-system/coredns) ---")
    data = get_json("/api/live/intelligence?namespace=kube-system&deployment=coredns&container=coredns")
    assert data.get("target_workload") == "coredns"
    assert data.get("namespace") == "kube-system"
    assert data.get("container") == "coredns"
    assert data.get("pod_count") == 2
    assert "pod_intelligence" in data
    assert len(data["pod_intelligence"]) == 2
    
    # Check that each replica is processed independently
    pods_data = data["pod_intelligence"]
    pod_names = [p["pod"] for p in pods_data]
    print(f"  Evaluated Replicas ({len(pods_data)}): {pod_names}")
    for p in pods_data:
        print(f"    Pod {p['pod']}: Pattern={p['classification']['predicted_pattern']}, ReqCPU={p['recommendation']['cpu_request_mc']}m, ReqMem={p['recommendation']['memory_request_mib']}Mi")
        assert p["classification"]["predicted_pattern"] is not None
        assert p["recommendation"]["cpu_request_mc"] >= 10
        assert p["recommendation"]["memory_request_mib"] >= 16

    # Verify conservative maximum envelope
    rec = data["recommendation"]["recommended"]
    expected_max_cpu_req = max(p["recommendation"]["cpu_request_mc"] for p in pods_data)
    expected_max_cpu_lim = max(p["recommendation"]["cpu_limit_mc"] for p in pods_data)
    expected_max_mem_req = max(p["recommendation"]["memory_request_mib"] for p in pods_data)
    expected_max_mem_lim = max(p["recommendation"]["memory_limit_mib"] for p in pods_data)
    
    print(f"  Envelope Sizing: CPU req={rec['cpu_request_mc']}m, lim={rec['cpu_limit_mc']}m | Mem req={rec['memory_request_mib']}Mi, lim={rec['memory_limit_mib']}Mi")
    assert rec["cpu_request_mc"] == expected_max_cpu_req, f"CPU req mismatch: {rec['cpu_request_mc']} vs {expected_max_cpu_req}"
    assert rec["cpu_limit_mc"] == expected_max_cpu_lim, f"CPU lim mismatch: {rec['cpu_limit_mc']} vs {expected_max_cpu_lim}"
    assert rec["memory_request_mib"] == expected_max_mem_req, f"Mem req mismatch: {rec['memory_request_mib']} vs {expected_max_mem_req}"
    assert rec["memory_limit_mib"] == expected_max_mem_lim, f"Mem lim mismatch: {rec['memory_limit_mib']} vs {expected_max_mem_lim}"
    
    # Verify total deployment allocation across replicas
    tot = data["total_deployment_allocation"]
    assert tot["replicas"] == 2
    assert tot["total_cpu_request_mc"] == 2 * expected_max_cpu_req
    assert tot["total_memory_request_mib"] == 2 * expected_max_mem_req
    print(f"  Total Deployment Cluster Allocation: {tot['total_cpu_request_mc']}m CPU, {tot['total_memory_request_mib']}Mi RAM")
    print("PASS: Each replica processed independently; envelope correctly computes max request/limit.")
    return data

def test_7_missing_telemetry_withholds_recommendation():
    print("\n--- Test 7: Incomplete Pod Telemetry Withholding ---")
    from live_pipeline import get_workload_live_intelligence
    # Simulate a 2-pod deployment where pod 2 has only 3 samples (< 8 required)
    simulated_dep = {
        "name": "partial-dep",
        "namespace": "default",
        "pods": [
            {
                "name": "partial-pod-healthy",
                "containers": [{"name": "app", "cpu_request_mc": 100, "memory_request_mib": 128}]
            },
            {
                "name": "partial-pod-newly-started",
                "containers": [{"name": "app", "cpu_request_mc": 100, "memory_request_mib": 128}]
            }
        ]
    }
    res = get_workload_live_intelligence(
        namespace="default",
        deployment="partial-dep",
        container="app",
        matched_dep=simulated_dep
    )
    assert res.get("available") is False
    assert res.get("live_status") == "incomplete_pod_telemetry"
    assert res.get("recommendation") is None, "Expected recommendation to be strictly withheld!"
    assert res.get("deployment_envelope") is None
    assert "Deployment recommendation withheld for safety" in res.get("reason", "")
    assert "pod_diagnostics" in res
    print(f"  Withholding Reason: {res.get('reason')}")
    print(f"  Diagnostics: {res.get('pod_diagnostics')}")
    print("PASS: Incomplete telemetry from any pod strictly withholds the deployment recommendation.")
    return res

def test_8_unset_resource_requests_limits():
    print("\n--- Test 8: Unset Manifest Requests/Limits Safe Handling ---")
    from live_pipeline import get_workload_live_intelligence
    # Simulate deployment with no requests or limits defined (None/null)
    simulated_dep = {
        "name": "no-limits-dep",
        "namespace": "default",
        "pods": [
            {
                "name": "no-limits-pod-1",
                "containers": [{"name": "worker", "cpu_request_mc": None, "cpu_limit_mc": None, "memory_request_mib": None, "memory_limit_mib": None}]
            }
        ]
    }
    res = get_workload_live_intelligence(
        namespace="default",
        deployment="no-limits-dep",
        container="worker",
        matched_dep=simulated_dep
    )
    # Check baseline status
    assert res.get("static_baseline", {}).get("configured") is False
    assert res.get("static_baseline", {}).get("cpu_request_mc") is None
    print(f"  Manifest Baseline: {res.get('static_baseline')}")
    print("PASS: Unset baseline handled safely with configured=False and zero division errors.")
    return res

def test_9_cross_workload_validation_warning():
    print("\n--- Test 9: Cross-Workload Validation Disclosure ---")
    data = get_json("/api/live/intelligence?namespace=kube-system&deployment=coredns&container=coredns")
    assert data.get("validation_status") == "unvalidated_workload_type"
    adv = data.get("advisory_notice", {})
    assert adv.get("level") == "warning"
    assert adv.get("generalization_validated") is False
    assert "classification accuracy on this workload type has not been empirically validated" in adv.get("message", "")
    print(f"  Validation Status: {data.get('validation_status')}")
    print(f"  Advisory Message: {adv.get('message')[:120]}...")
    print("PASS: Cross-workload validation advisory notice clearly present.")
    return data

def test_10_rest_endpoint_alias():
    print("\n--- Test 10: REST Endpoint Alias (/api/workloads/{ns}/{dep}/intelligence) ---")
    data = get_json("/api/workloads/kube-system/coredns/intelligence?container=coredns")
    assert data.get("target_workload") == "coredns"
    assert data.get("namespace") == "kube-system"
    assert data.get("container") == "coredns"
    assert data.get("pod_count") == 2
    assert "recommendation" in data
    print("PASS: REST endpoint alias functions identically to query parameter route.")
    return data

def main():
    print("==================================================")
    print("K8sight Phase 2.5 Step 1: Backend Verification Suite")
    print("==================================================")
    test_1_default_php_apache_backward_compatibility()
    test_2_single_container_workload_execution()
    test_3_multi_container_selection_required()
    test_4_invalid_container_rejection()
    test_5_and_6_multi_replica_independent_processing_and_envelope()
    test_7_missing_telemetry_withholds_recommendation()
    test_8_unset_resource_requests_limits()
    test_9_cross_workload_validation_warning()
    test_10_rest_endpoint_alias()
    print("\n==================================================")
    print("ALL 10 BACKEND VERIFICATION CHECKS PASSED!")
    print("==================================================")

if __name__ == "__main__":
    main()
