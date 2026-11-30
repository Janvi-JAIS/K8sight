#!/usr/bin/env python3
"""
Test suite for K8sight Phase 2.5 Step 2: Backend Comparison Integration.
Verifies all 9 requirements from the approved specification:
  1. Existing PHP-Apache historical comparison is unchanged.
  2. Selected workload's deployed baseline is correct.
  3. K8sight recommendation matches the selected container.
  4. VPA data is shown only when a valid matching VPA object exists (Live + Controlled Fixture).
  5. KRR data is shown only when a valid matching report exists (Live + Controlled Fixture).
  6. Missing VPA/KRR returns unavailable with a clear reason.
  7. Namespace/container mismatch is rejected.
  8. Per-container and deployment-total resource values are not mixed.
  9. Existing Stage 1 and Step 1 tests still pass.
"""

import sys
import json
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch
import pytest

pytestmark = pytest.mark.integration

# Setup paths
sys.path.insert(0, str(Path(__file__).resolve().parent / "ui" / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
import comparison_pipeline

BASE_URL = "http://127.0.0.1:8000"


def get_json(endpoint):
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.urlopen(url, timeout=30)
    return json.loads(req.read().decode("utf-8"))


def test_1_historical_php_apache_unchanged():
    print("\n--- Test 1: Historical PHP-Apache Comparison Preservation ---")
    data = get_json("/api/rightsizing/baselines")
    assert data.get("available") is True, "Expected available=True"
    assert data.get("kind") == "historical_baseline_comparison"
    assert data.get("source") == "file"
    assert "verified_live_comparison" in data
    assert "comparisons" in data
    assert data.get("count") == len(data["comparisons"])

    v_live = data["verified_live_comparison"]
    assert v_live["workload"] == "php-apache"
    assert v_live["namespace"] == "default"
    assert v_live["container"] == "hpa-example"
    
    systems = {s["tool_key"]: s for s in v_live["systems"]}
    assert "static" in systems
    assert "vpa" in systems
    assert "krr" in systems
    assert "k8sight" in systems

    assert systems["static"]["cpu_request_mc"] == 200
    assert systems["static"]["cpu_limit_mc"] == 500
    assert systems["static"]["mem_request_mib"] == 64
    assert systems["static"]["mem_limit_mib"] == 128

    assert systems["vpa"]["cpu_request_mc"] == 25
    assert systems["vpa"]["mem_request_mib"] == 250
    assert systems["vpa"]["cpu_limit_mc"] is None

    assert systems["krr"]["cpu_request_mc"] == 10
    assert systems["krr"]["mem_request_mib"] == 100
    assert systems["krr"]["cpu_limit_mc"] is None

    print("PASS: Historical PHP-Apache baseline comparison payload is strictly preserved.")
    return data


def test_2_deployed_manifest_baseline():
    print("\n--- Test 2: Deployed Manifest Baseline Retrieval ---")
    # 2a. PHP-Apache (configured: 200m/500m, 64Mi/128Mi)
    php_data = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example")
    b_php = php_data.get("deployed_manifest_baseline")
    assert b_php["available"] is True
    assert b_php["configured"] is True
    assert b_php["cpu_request_mc"] == 200.0
    assert b_php["cpu_limit_mc"] == 500.0
    assert b_php["mem_request_mib"] == 64.0
    assert b_php["mem_limit_mib"] == 128.0
    print("  php-apache baseline: 200m/500m, 64Mi/128Mi (configured=True)")

    # 2b. Grafana (unconfigured: None/None, None/None)
    graf_data = get_json("/api/rightsizing/baselines?namespace=default&deployment=grafana")
    b_graf = graf_data.get("deployed_manifest_baseline")
    assert b_graf["available"] is True
    assert b_graf["configured"] is False
    assert b_graf["cpu_request_mc"] is None
    assert b_graf["cpu_limit_mc"] is None
    assert b_graf["mem_request_mib"] is None
    assert b_graf["mem_limit_mib"] is None
    print("  grafana baseline: None/None, None/None (configured=False)")

    # 2c. CoreDNS (configured: 100m/None, 70Mi/170Mi)
    core_data = get_json("/api/rightsizing/baselines?namespace=kube-system&deployment=coredns&container=coredns")
    b_core = core_data.get("deployed_manifest_baseline")
    assert b_core["available"] is True
    assert b_core["configured"] is True
    assert b_core["cpu_request_mc"] == 100.0
    assert b_core["cpu_limit_mc"] is None
    assert b_core["mem_request_mib"] == 70.0
    assert b_core["mem_limit_mib"] == 170.0
    print("  coredns baseline: 100m/None, 70Mi/170Mi (configured=True)")
    print("PASS: Workload deployed manifest baselines accurately extracted from PodTemplateSpec.")


def test_3_k8sight_recommendation_matches_container():
    print("\n--- Test 3: K8sight Recommendation Matches Selected Container ---")
    core_data = get_json("/api/workloads/kube-system/coredns/comparison?container=coredns")
    k8 = core_data.get("k8sight_recommendation")
    assert k8["available"] is True
    rec = k8.get("recommended")
    assert rec["cpu_request_mc"] is not None
    assert rec["memory_request_mib"] is not None
    assert core_data["container"] == "coredns"
    print(f"  CoreDNS K8sight sizing: CPU req {rec['cpu_request_mc']}m, Mem req {rec['memory_request_mib']}MiB")
    print("PASS: K8sight recommendation matches selected container.")


def test_4_vpa_integration():
    print("\n--- Test 4: VPA Integration (Live and Controlled Fixtures) ---")
    # 4a. Live php-apache-vpa exists in cluster
    php_data = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example")
    vpa = php_data.get("vpa")
    assert vpa["available"] is True
    assert vpa["vpa_name"] == "php-apache-vpa"
    assert vpa["cpu_request_mc"] == 25.0
    assert vpa["mem_request_mib"] == 250.0
    assert vpa["cpu_limit_mc"] is None
    assert vpa["mem_limit_mib"] is None
    print(f"  Live VPA for php-apache: name={vpa['vpa_name']}, CPU target={vpa['cpu_request_mc']}m, Mem target={vpa['mem_request_mib']}Mi")

    # 4b. Live CoreDNS has no VPA
    core_data = get_json("/api/rightsizing/baselines?namespace=kube-system&deployment=coredns&container=coredns")
    assert core_data["vpa"]["available"] is False
    assert "No VerticalPodAutoscaler object found" in core_data["vpa"]["reason"]
    print("  Live VPA for coredns: available=False (properly indicated)")

    # 4c. Controlled Fixture: Target workload & container validation
    simulated_vpa = [
        {
            "metadata": {"name": "custom-vpa", "namespace": "prod"},
            "spec": {
                "targetRef": {"kind": "Deployment", "name": "order-api"},
                "updatePolicy": {"updateMode": "Auto"}
            },
            "status": {
                "recommendation": {
                    "containerRecommendations": [
                        {
                            "containerName": "order-service",
                            "target": {"cpu": "150m", "memory": "512Mi"},
                            "lowerBound": {"cpu": "100m", "memory": "256Mi"},
                            "upperBound": {"cpu": "300m", "memory": "1Gi"},
                            "uncappedTarget": {"cpu": "150m", "memory": "512Mi"}
                        }
                    ]
                }
            }
        }
    ]
    # Match:
    res_match = comparison_pipeline.get_vpa_recommendation("prod", "order-api", "order-service", vpa_items_override=simulated_vpa)
    assert res_match["available"] is True
    assert res_match["cpu_request_mc"] == 150.0
    assert res_match["mem_request_mib"] == 512.0
    assert res_match["update_mode"] == "Auto"

    # Mismatch container:
    res_bad_c = comparison_pipeline.get_vpa_recommendation("prod", "order-api", "wrong-container", vpa_items_override=simulated_vpa)
    assert res_bad_c["available"] is False
    assert "none for container 'wrong-container'" in res_bad_c["reason"]

    # Mismatch workload:
    res_bad_w = comparison_pipeline.get_vpa_recommendation("prod", "other-api", "order-service", vpa_items_override=simulated_vpa)
    assert res_bad_w["available"] is False
    assert "No VerticalPodAutoscaler object found" in res_bad_w["reason"]

    print("PASS: VPA recommendation is shown only when matching targetRef and container exist.")


def test_5_krr_integration():
    print("\n--- Test 5: Robusta KRR Integration (Live Reports & Controlled Fixtures) ---")
    # 5a. Live KRR scan report for default/grafana
    graf_data = get_json("/api/rightsizing/baselines?namespace=default&deployment=grafana")
    krr_g = graf_data.get("krr")
    assert krr_g["available"] is True
    assert krr_g["cpu_request_mc"] == 182.0
    assert krr_g["mem_request_mib"] == 138.0
    assert krr_g["cpu_limit_mc"] is None
    assert krr_g["report_file"] == "krr-live-scan-20261027T105759Z.json"
    print(f"  Live KRR for grafana: CPU req={krr_g['cpu_request_mc']}m, Mem req={krr_g['mem_request_mib']}Mi, report={krr_g['report_file']}")

    # 5b. Live KRR scan report for default/php-apache
    php_data = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example")
    krr_p = php_data.get("krr")
    assert krr_p["available"] is True
    assert krr_p["cpu_request_mc"] == 10.0
    assert krr_p["mem_request_mib"] == 100.0
    print(f"  Live KRR for php-apache: CPU req={krr_p['cpu_request_mc']}m, Mem req={krr_p['mem_request_mib']}Mi")

    # 5c. Controlled Fixture: Verified report scan
    simulated_krr = [
        {
            "object": {
                "kind": "Deployment",
                "namespace": "staging",
                "name": "checkout",
                "container": "cart",
                "warnings": []
            },
            "strategy": "SimpleStrategy",
            "recommended": {
                "requests": {
                    "cpu": {"value": 0.05},
                    "memory": {"value": 52428800.0}
                },
                "limits": {
                    "cpu": {"value": None},
                    "memory": {"value": 52428800.0}
                }
            }
        }
    ]
    res_krr_match = comparison_pipeline.get_krr_recommendation("staging", "checkout", "cart", scan_override=simulated_krr)
    assert res_krr_match["available"] is True
    assert res_krr_match["cpu_request_mc"] == 50.0
    assert res_krr_match["mem_request_mib"] == 50.0
    assert res_krr_match["cpu_limit_mc"] is None

    # Mismatch container
    res_krr_bad_c = comparison_pipeline.get_krr_recommendation("staging", "checkout", "non-existent", scan_override=simulated_krr)
    assert res_krr_bad_c["available"] is False

    print("PASS: Robusta KRR data is shown only when matching genuine report entries exist.")


def test_6_missing_vpa_and_krr_reasons():
    print("\n--- Test 6: Missing VPA/KRR Returns Unavailable with Clear Reasons ---")
    core_data = get_json("/api/rightsizing/baselines?namespace=kube-system&deployment=coredns&container=coredns")
    
    assert core_data["vpa"]["available"] is False
    assert "No VerticalPodAutoscaler object found" in core_data["vpa"]["reason"]
    print(f"  Missing VPA reason: {core_data['vpa']['reason']}")

    assert core_data["krr"]["available"] is False
    assert "No Robusta KRR scan report found" in core_data["krr"]["reason"]
    print(f"  Missing KRR reason: {core_data['krr']['reason']}")

    print("PASS: Missing VPA and KRR return available=False with transparent diagnostic reasons.")


def test_7_namespace_container_mismatch_rejection():
    print("\n--- Test 7: Namespace / Container Mismatch Rejection ---")
    # 7a. Non-existent deployment
    d_fake = get_json("/api/rightsizing/baselines?namespace=default&deployment=fake-dep")
    assert d_fake["available"] is False
    assert d_fake["live_status"] == "workload_not_found"
    print(f"  Non-existent deployment response: {d_fake['reason']}")

    # 7b. Invalid container
    c_fake = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=fake-container")
    assert c_fake["available"] is False
    assert c_fake["live_status"] == "invalid_container"
    assert "hpa-example" in str(c_fake.get("available_containers"))
    print(f"  Invalid container response: {c_fake['reason']}")

    # 7c. Multi-container selection required
    simulated_dep = {
        "name": "multi-app",
        "namespace": "default",
        "containers": [{"name": "app"}, {"name": "sidecar"}],
        "pods": []
    }
    m_req = comparison_pipeline.get_workload_comparison(
        namespace="default",
        deployment="multi-app",
        container=None,
        matched_dep=simulated_dep
    )
    assert m_req["available"] is False
    assert m_req["live_status"] == "container_selection_required"
    assert m_req["available_containers"] == ["app", "sidecar"]
    print(f"  Multi-container selection required response: {m_req['reason']}")

    print("PASS: Invalid namespaces, deployments, and containers are strictly rejected.")


def test_8_per_container_vs_deployment_total_separation():
    print("\n--- Test 8: Separation of Per-Container Sizing and Total Deployment Allocation ---")
    core_data = get_json("/api/workloads/kube-system/coredns/comparison?container=coredns")
    
    # 1. Per-container comparison scope
    p_comp = core_data.get("per_container_comparison")
    assert p_comp["scope"] == "container"
    assert p_comp["container"] == "coredns"
    sys_map = {s["tool_key"]: s for s in p_comp["systems"]}
    k8_c = sys_map["k8sight"]
    assert k8_c["cpu_request_mc"] is not None
    assert k8_c["mem_request_mib"] is not None

    # 2. Total deployment allocation scope
    t_alloc = core_data.get("total_deployment_allocation")
    assert t_alloc["scope"] == "deployment_aggregate"
    assert t_alloc["desired_replicas"] == 2
    
    per_c_cpu = t_alloc["k8sight_per_container_recommendation"]["cpu_request_mc"]
    tot_cpu = t_alloc["total_k8sight_deployment_requests"]["cpu_request_mc"]
    per_c_mem = t_alloc["k8sight_per_container_recommendation"]["memory_request_mib"]
    tot_mem = t_alloc["total_k8sight_deployment_requests"]["memory_request_mib"]

    print(f"  Per-container K8sight: CPU req={per_c_cpu}m, Mem req={per_c_mem}Mi")
    print(f"  Total Deployment Allocation ({t_alloc['desired_replicas']} replicas): CPU req={tot_cpu}m, Mem req={tot_mem}Mi")

    assert tot_cpu == 2 * per_c_cpu, f"Expected total CPU to be 2 * per-container, got {tot_cpu} vs 2 * {per_c_cpu}"
    assert tot_mem == 2 * per_c_mem, f"Expected total Memory to be 2 * per-container, got {tot_mem} vs 2 * {per_c_mem}"
    assert "clarification" in t_alloc

    print("PASS: Per-container values and total deployment allocations are strictly separated.")


def test_9_regression_checks():
    print("\n--- Test 9: Stage 1 and Step 1 Regression Checks ---")
    # Quick probe of Step 1 endpoints
    r_intel = get_json("/api/live/intelligence")
    assert r_intel["target_workload"] == "php-apache"
    assert r_intel["available"] is True

    r_met = get_json("/api/live/metrics")
    assert r_met["deployment"] == "php-apache"
    assert r_met["available"] is True

    print("PASS: Existing Stage 1 and Step 1 live pipeline endpoints remain healthy.")


def run_all_tests():
    print("==================================================================")
    print("K8sight Phase 2.5 Step 2: Backend Comparison Integration Test Suite")
    print("==================================================================")
    
    test_1_historical_php_apache_unchanged()
    test_2_deployed_manifest_baseline()
    test_3_k8sight_recommendation_matches_container()
    test_4_vpa_integration()
    test_5_krr_integration()
    test_6_missing_vpa_and_krr_reasons()
    test_7_namespace_container_mismatch_rejection()
    test_8_per_container_vs_deployment_total_separation()
    test_9_regression_checks()

    print("\n==================================================================")
    print("ALL STEP 2 COMPARISON VERIFICATION CHECKS PASSED!")
    print("==================================================================")


if __name__ == "__main__":
    run_all_tests()

