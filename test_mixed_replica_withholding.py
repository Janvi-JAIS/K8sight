#!/usr/bin/env python3
"""
Controlled Fixture Test for Phase 2.5: Mixed Healthy & Incomplete Replica Telemetry.
Simulates a 2-replica deployment where:
  - Pod A (replica-a): 10 valid aligned samples (>= 8 required -> READY)
  - Pod B (replica-b): 3 valid aligned samples (< 8 required -> INCOMPLETE, 5 needed)

Verifies:
  1. live_status == "incomplete_pod_telemetry"
  2. recommendation is None (strictly withheld)
  3. deployment_envelope is None
  4. pod_diagnostics accurately reports Pod A as ready and Pod B as incomplete with samples_needed=5.
"""

import sys
from pathlib import Path
from unittest.mock import patch

# Setup paths
sys.path.insert(0, str(Path(__file__).resolve().parent / "ui" / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_pipeline

def test_mixed_replica_telemetry_withholding():
    print("==================================================================")
    print("CONTROLLED FIXTURE TEST: Mixed Healthy / Incomplete Replicas")
    print("MODE: Simulated Controlled Fixture (Mocks Prometheus Range Queries)")
    print("==================================================================")

    now = 1700000000
    # 10 aligned samples for replica-a (at 15s step)
    pts_10 = [(now - (10 - i) * 15, 0.05 + i * 0.001) for i in range(10)]
    pts_10_mem = [(now - (10 - i) * 15, 50.0 * 1024 * 1024) for i in range(10)]
    
    # 3 aligned samples for replica-b (at 15s step)
    pts_3 = [(now - (3 - i) * 15, 0.08 + i * 0.001) for i in range(3)]
    pts_3_mem = [(now - (3 - i) * 15, 60.0 * 1024 * 1024) for i in range(3)]

    def mock_fetch_prometheus_range(query, start_ts, end_ts, step_seconds=15):
        if 'pod="replica-a"' in query:
            return pts_10 if "cpu" in query else pts_10_mem
        elif 'pod="replica-b"' in query:
            return pts_3 if "cpu" in query else pts_3_mem
        return []

    simulated_dep = {
        "name": "payment-service",
        "namespace": "prod",
        "pods": [
            {
                "name": "replica-a",
                "containers": [
                    {
                        "name": "payment-api",
                        "cpu_request_mc": 100,
                        "cpu_limit_mc": 200,
                        "memory_request_mib": 128,
                        "memory_limit_mib": 256
                    }
                ]
            },
            {
                "name": "replica-b",
                "containers": [
                    {
                        "name": "payment-api",
                        "cpu_request_mc": 100,
                        "cpu_limit_mc": 200,
                        "memory_request_mib": 128,
                        "memory_limit_mib": 256
                    }
                ]
            }
        ]
    }

    with patch.object(live_pipeline, "fetch_prometheus_range", side_effect=mock_fetch_prometheus_range):
        result = live_pipeline.get_workload_live_intelligence(
            namespace="prod",
            deployment="payment-service",
            container="payment-api",
            matched_dep=simulated_dep
        )

    print("\n[RESULT PAYLOAD SUMMARY]")
    print(f"  available: {result.get('available')}")
    print(f"  live_status: {result.get('live_status')}")
    print(f"  target_workload: {result.get('target_workload')}")
    print(f"  container: {result.get('container')}")
    print(f"  pod_count: {result.get('pod_count')}")
    print(f"  ready_pod_count: {result.get('ready_pod_count')}")
    print(f"  reason: {result.get('reason')}")
    print(f"  recommendation: {result.get('recommendation')}")
    print(f"  deployment_envelope: {result.get('deployment_envelope')}")
    print("\n[PER-POD DIAGNOSTICS]")
    for d in result.get("pod_diagnostics", []):
        print(f"  Pod {d['pod']}: sample_count={d['sample_count']}, ready={d['ready']}, samples_needed={d['samples_needed']}, latest_cpu={d['latest_cpu_mc']}m, latest_mem={d['latest_mem_mib']}MiB")

    # Assertions
    assert result.get("available") is False, "Expected available=False"
    assert result.get("live_status") == "incomplete_pod_telemetry", f"Expected live_status=incomplete_pod_telemetry, got {result.get('live_status')}"
    assert result.get("recommendation") is None, "Expected recommendation=None (strictly withheld!)"
    assert result.get("deployment_envelope") is None, "Expected deployment_envelope=None"
    assert result.get("pod_count") == 2
    assert result.get("ready_pod_count") == 1, f"Expected exactly 1 ready pod, got {result.get('ready_pod_count')}"
    assert "1 of 2 replicas have insufficient telemetry" in result.get("reason", "")
    
    diags = {d["pod"]: d for d in result.get("pod_diagnostics", [])}
    assert diags["replica-a"]["ready"] is True
    assert diags["replica-a"]["sample_count"] == 10
    assert diags["replica-a"]["samples_needed"] == 0
    assert diags["replica-b"]["ready"] is False
    assert diags["replica-b"]["sample_count"] == 3
    assert diags["replica-b"]["samples_needed"] == 5

    print("\n==================================================================")
    print("VERIFICATION RESULT: PASS")
    print("Pod A confirmed READY (10 samples).")
    print("Pod B confirmed INCOMPLETE (3 samples, 5 needed).")
    print("Deployment recommendation STRICTLY WITHHELD as required.")
    print("==================================================================")

if __name__ == "__main__":
    test_mixed_replica_telemetry_withholding()

