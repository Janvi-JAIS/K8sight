#!/usr/bin/env python3
"""
Test suite for Phase 2.4 API Verification.
Tests multi-replica telemetry, workload switching, and live endpoints.
Requires running backend (marked as integration test).
"""

import json
import urllib.request
import urllib.error
import sys
import pytest

pytestmark = pytest.mark.integration


def run_test(name, url, expect_status=200):
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            status = response.status
            body = response.read().decode("utf-8")
            data = json.loads(body)
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            return json.loads(body)
        except Exception:
            return {"error": body}
    except Exception as e:
        return {"error": str(e)}


def test_stage1_backward_compatibility():
    r1 = run_test(
        "Stage 1 Backward Compatibility (GET /api/live/metrics without params)",
        "http://127.0.0.1:8000/api/live/metrics",
        expect_status=200,
    )
    assert r1.get("deployment") == "php-apache" or r1.get("target_workload") == "php-apache", "Stage 1 target_workload mismatch"
    assert "series" in r1 or "cpu_millicores" in r1, "series or cpu_millicores missing"
    assert r1.get("count") > 0, f"Expected count > 0, got {r1.get('count')}"
    assert r1.get("source") == "live", f"source mismatch: {r1.get('source')}"
    assert r1.get("live_status") == "connected", f"live_status mismatch: {r1.get('live_status')}"


def test_multi_replica_telemetry():
    r2 = run_test(
        "Multi-Replica Telemetry (GET /api/live/metrics?namespace=kube-system&deployment=coredns)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns",
        expect_status=200,
    )
    assert r2.get("deployment") == "coredns", f"Expected coredns, got {r2.get('deployment')}"
    assert r2.get("namespace") == "kube-system", f"Expected kube-system, got {r2.get('namespace')}"
    assert r2.get("pod_count") == 2, f"Expected 2 pods, got {r2.get('pod_count')}"
    assert len(r2.get("pod_breakdown", [])) == 2, f"Expected 2 pods in breakdown, got {len(r2.get('pod_breakdown', []))}"
    assert r2.get("aggregation_mode") == "deployment_sum"


def test_single_replica_workload():
    r3 = run_test(
        "Single-Replica Workload (GET /api/live/metrics?namespace=default&deployment=grafana)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=grafana",
        expect_status=200,
    )
    assert r3.get("deployment") == "grafana"
    assert r3.get("pod_count") == 1


def test_workload_switching_isolation():
    w1 = run_test("Switch 1: php-apache", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache")
    w2 = run_test("Switch 2: coredns", "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns")
    w3 = run_test("Switch 3: grafana", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=grafana")
    w4 = run_test("Switch 4: return to php-apache", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache")
    assert w1.get("deployment") == "php-apache" and w1.get("selected_pods") == ["php-apache-85668bb794-z45cl"]
    assert w2.get("deployment") == "coredns" and len(w2.get("selected_pods", [])) == 2
    assert w3.get("deployment") == "grafana" and w3.get("selected_pods") == ["grafana-89b848689-5lvv2"]
    assert w4.get("deployment") == "php-apache" and w4.get("selected_pods") == ["php-apache-85668bb794-z45cl"]


def test_invalid_workload_handling():
    r5 = run_test(
        "Invalid Workload Handling (GET /api/live/metrics?namespace=fake-ns&deployment=fake-dep)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=fake-ns&deployment=fake-dep",
        expect_status=200,
    )
    assert r5.get("live_status") == "not_found", "Expected not_found live_status"


def test_stage1_live_intelligence():
    r6 = run_test(
        "Stage 1 Live Intelligence Target (GET /api/live/intelligence)",
        "http://127.0.0.1:8000/api/live/intelligence",
        expect_status=200,
    )
    assert "classification" in r6, "classification missing"
    assert "recommendation" in r6, "recommendation missing"
    assert "cpu_forecast" in r6, "cpu_forecast missing"


if __name__ == "__main__":
    test_stage1_backward_compatibility()
    test_multi_replica_telemetry()
    test_single_replica_workload()
    test_workload_switching_isolation()
    test_invalid_workload_handling()
    test_stage1_live_intelligence()
    print("ALL TESTS PASSED")
