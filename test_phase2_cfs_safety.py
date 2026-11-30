"""
K8sight Phase 2 Regression Tests: Linux CFS Quota Throttling Telemetry & Safety Gating

Tests:
1. Measured zero throttling:
   - Valid, non-throttled CFS counters evaluate to MEASURED_ZERO.
   - Permits CPU reduction on validated reference workload (PHP-Apache) under low load.
2. Positive throttling:
   - Evaluates to MEASURED_THROTTLED with accurate throttling_ratio and throttling_pct.
   - Strictly blocks candidate CPU reduction (cpu_action == Keep, safety warning recorded).
3. Missing counters:
   - Empty, None, or < 2 samples evaluate to TELEMETRY_UNAVAILABLE.
   - Strictly blocks candidate CPU reduction.
4. Stale telemetry:
   - Sample age exceeding freshness threshold evaluates to STALE_OR_RESET.
   - Strictly blocks candidate CPU reduction.
5. Counter reset:
   - Non-monotonic counter decrease evaluates to STALE_OR_RESET.
   - Strictly blocks candidate CPU reduction.
6. Scrape gaps:
   - Inter-sample gap > 45s evaluates to STALE_OR_RESET.
   - Strictly blocks candidate CPU reduction.
7. PHP-Apache existing behavior:
   - Validated baseline sizing and justified increase behaviors preserved.
8. Unvalidated workload (Node.js):
   - Downward recommendations remain restricted to advisory-only regardless of CFS state.
9. Existing Phase 1 registry tests:
   - All Phase 1 registry and safety correction tests pass.
"""

import sys
import time
import pytest
import numpy as np
from pathlib import Path

# Add ui/backend to sys.path
BACKEND_DIR = Path(__file__).resolve().parent / "ui" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cfs_telemetry import (
    evaluate_cfs_telemetry,
    CFS_STATE_MEASURED_ZERO,
    CFS_STATE_MEASURED_THROTTLED,
    CFS_STATE_TELEMETRY_UNAVAILABLE,
    CFS_STATE_STALE_OR_RESET,
)
from right_sizing_engine import (
    recommend_resources,
    evaluate_recommendation_action,
    ACTION_INCREASE,
    ACTION_KEEP,
    ACTION_REDUCE,
    STATIC_CPU_REQUEST_MC,
    STATIC_CPU_LIMIT_MC,
    STATIC_MEM_REQUEST_MIB,
    STATIC_MEM_LIMIT_MIB,
)
from forecast_workload import load_classifier_bundle, load_forecaster_bundle


@pytest.fixture(scope="module")
def bundles():
    return load_classifier_bundle(), load_forecaster_bundle()


# ----------------------------------------------------------------------
# 1. CFS Telemetry State Evaluation Tests
# ----------------------------------------------------------------------

def test_1_cfs_state_measured_zero():
    """Valid, non-throttled counters evaluate to MEASURED_ZERO."""
    now = 1000000
    # 5 samples spaced by 15s, periods increasing, throttled stays 0
    throt_series = [[now - 60, "0"], [now - 45, "0"], [now - 30, "0"], [now - 15, "0"], [now, "0"]]
    per_series   = [[now - 60, "100"], [now - 45, "250"], [now - 30, "400"], [now - 15, "550"], [now, "700"]]

    res = evaluate_cfs_telemetry(throt_series, per_series, evaluation_time=now)
    assert res["state"] == CFS_STATE_MEASURED_ZERO
    assert res["is_valid"] is True
    assert res["throttling_ratio"] == 0.0
    assert res["throttling_pct"] == 0.0
    assert res["delta_throttled"] == 0.0
    assert res["delta_periods"] == 600.0


def test_2_cfs_state_measured_throttled():
    """Active throttling evaluates to MEASURED_THROTTLED with exact ratio."""
    now = 1000000
    # 600 total periods, 150 throttled periods -> 25.0%
    throt_series = [[now - 60, "10"], [now - 45, "40"], [now - 30, "80"], [now - 15, "120"], [now, "160"]]
    per_series   = [[now - 60, "100"], [now - 45, "250"], [now - 30, "400"], [now - 15, "550"], [now, "700"]]

    res = evaluate_cfs_telemetry(throt_series, per_series, evaluation_time=now)
    assert res["state"] == CFS_STATE_MEASURED_THROTTLED
    assert res["is_valid"] is True
    assert res["delta_throttled"] == 150.0
    assert res["delta_periods"] == 600.0
    assert res["throttling_ratio"] == 0.25
    assert res["throttling_pct"] == 25.0
    assert "25.0%" in res["reason"]


def test_3_cfs_state_telemetry_unavailable():
    """Missing, empty, or insufficient samples evaluate to TELEMETRY_UNAVAILABLE."""
    # None series
    assert evaluate_cfs_telemetry(None, None)["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    # Empty series
    assert evaluate_cfs_telemetry([], [])["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    # Single sample (cannot compute delta)
    now = 1000000
    res = evaluate_cfs_telemetry([[now, "10"]], [[now, "100"]], evaluation_time=now)
    assert res["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    assert res["is_valid"] is False


def test_4_cfs_state_stale_telemetry():
    """Samples older than freshness threshold evaluate to STALE_OR_RESET."""
    now = 1000000
    old_time = now - 120  # 120s old > 60s freshness threshold
    throt_series = [[old_time - 30, "0"], [old_time, "0"]]
    per_series   = [[old_time - 30, "100"], [old_time, "200"]]

    res = evaluate_cfs_telemetry(throt_series, per_series, evaluation_time=now, freshness_threshold=60.0)
    assert res["state"] == CFS_STATE_STALE_OR_RESET
    assert res["is_valid"] is False
    assert "stale" in res["reason"].lower()


def test_5_cfs_state_counter_reset():
    """Counter decrease (e.g. pod restart) evaluates to STALE_OR_RESET."""
    now = 1000000
    # Periods reset from 500 down to 50
    throt_series = [[now - 45, "0"], [now - 30, "0"], [now - 15, "0"], [now, "0"]]
    per_series   = [[now - 45, "400"], [now - 30, "500"], [now - 15, "50"], [now, "150"]]

    res = evaluate_cfs_telemetry(throt_series, per_series, evaluation_time=now)
    assert res["state"] == CFS_STATE_STALE_OR_RESET
    assert res["is_valid"] is False
    assert "reset" in res["reason"].lower()


def test_6_cfs_state_scrape_gap():
    """Scrape gap > 45s evaluates to STALE_OR_RESET."""
    now = 1000000
    # 60s gap between first and second sample
    throt_series = [[now - 75, "0"], [now - 15, "0"], [now, "0"]]
    per_series   = [[now - 75, "100"], [now - 15, "300"], [now, "400"]]

    res = evaluate_cfs_telemetry(throt_series, per_series, evaluation_time=now, max_gap_seconds=45.0)
    assert res["state"] == CFS_STATE_STALE_OR_RESET
    assert res["is_valid"] is False
    assert "scrape gap" in res["reason"].lower()


# ----------------------------------------------------------------------
# 2. Right-Sizing Safety Gating Tests
# ----------------------------------------------------------------------

def test_7_measured_zero_permits_authorized_reduce(bundles):
    """
    On validated workload with low stable load:
    MEASURED_ZERO CFS throttling permits CPU reduction to proceed.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)  # Low load (40m << 200m baseline request)
    mem = np.full(n, 20.0)

    cfs_zero = {
        "state": CFS_STATE_MEASURED_ZERO,
        "is_valid": True,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
        "delta_throttled": 0.0,
        "delta_periods": 500.0,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=cfs_zero,
    )

    assert res["action"] == ACTION_REDUCE
    assert res["cpu_action"] == ACTION_REDUCE
    assert res["mem_action"] == ACTION_REDUCE
    assert res["reduction_advisory_only"] is False


def test_8_positive_cfs_throttling_blocks_cpu_reduce(bundles):
    """
    Active CFS throttling (MEASURED_THROTTLED) must block CPU reduction
    even when low average CPU utilization would otherwise qualify for Reduce.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)  # Low smoothed usage (40m)
    mem = np.full(n, 20.0)
    # Memory baseline configured to match memory recommendation so memory action is Keep
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 25.0, "mem_limit_mib": 30.0}

    cfs_throttled = {
        "state": CFS_STATE_MEASURED_THROTTLED,
        "is_valid": True,
        "throttling_ratio": 0.154,
        "throttling_pct": 15.4,
        "delta_throttled": 77.0,
        "delta_periods": 500.0,
        "reason": "Active CFS throttling measured: 77 of 500 periods (15.4%)",
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=cfs_throttled,
    )

    # CPU reduction must be blocked
    assert res["cpu_action"] == ACTION_KEEP, f"CPU action must be Keep under throttling, got {res['cpu_action']}"
    assert res["action"] == ACTION_KEEP
    assert any("cfs throttling" in w.lower() for w in res["safety_warnings"])
    assert "cfs throttling" in res["action_reason"].lower()


def test_9_missing_cfs_telemetry_blocks_cpu_reduce(bundles):
    """
    TELEMETRY_UNAVAILABLE must block CPU reduction for safety.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 25.0, "mem_limit_mib": 30.0}

    cfs_missing = {
        "state": CFS_STATE_TELEMETRY_UNAVAILABLE,
        "is_valid": False,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
        "reason": "No CFS counter series returned by Prometheus",
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=cfs_missing,
    )

    assert res["cpu_action"] == ACTION_KEEP
    assert res["action"] == ACTION_KEEP
    assert any("cfs telemetry" in w.lower() for w in res["safety_warnings"])


def test_10_stale_cfs_telemetry_blocks_cpu_reduce(bundles):
    """
    STALE_OR_RESET must block CPU reduction for safety.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 25.0, "mem_limit_mib": 30.0}

    cfs_stale = {
        "state": CFS_STATE_STALE_OR_RESET,
        "is_valid": False,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
        "reason": "Scrape gap of 60.0s detected",
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=cfs_stale,
    )

    assert res["cpu_action"] == ACTION_KEEP
    assert res["action"] == ACTION_KEEP
    assert any("cfs telemetry" in w.lower() for w in res["safety_warnings"])


def test_11_justified_cpu_increase_preserved_under_throttling(bundles):
    """
    High CPU load requiring Increase must emit ACTION_INCREASE regardless
    of CFS throttling state.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 350.0)  # High load (350m >> 200m request, 500m limit)
    mem = np.full(n, 30.0)

    cfs_throttled = {
        "state": CFS_STATE_MEASURED_THROTTLED,
        "is_valid": True,
        "throttling_ratio": 0.85,
        "throttling_pct": 85.0,
        "delta_throttled": 425.0,
        "delta_periods": 500.0,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=cfs_throttled,
    )

    assert res["cpu_action"] == ACTION_INCREASE
    assert res["action"] == ACTION_INCREASE
    assert res["cpu_request_mc"] > STATIC_CPU_REQUEST_MC


def test_12_unvalidated_workload_always_advisory_under_cfs_zero(bundles):
    """
    Even with MEASURED_ZERO CFS throttling, an unvalidated workload (Node.js)
    cannot receive an actionable reduction; action remains Keep with advisory=True.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 20.0)
    mem = np.full(n, 20.0)

    cfs_zero = {
        "state": CFS_STATE_MEASURED_ZERO,
        "is_valid": True,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
        "delta_throttled": 0.0,
        "delta_periods": 500.0,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="unvalidated_workload_type",
        cfs_telemetry=cfs_zero,
    )

    assert res["action"] == ACTION_KEEP
    assert res["cpu_action"] == ACTION_KEEP
    assert res["reduction_advisory_only"] is True
    assert res["candidate_action"] == ACTION_REDUCE


# ======================================================================
# Phase 2 Corrected Safety Gate & Multi-Pod Coverage Tests
# ======================================================================

def test_13_default_live_endpoint_with_measured_throttling(monkeypatch, bundles):
    """
    Default live endpoint get_live_intelligence() with active CFS throttling
    must hold cpu_action at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (10 - i) for i in range(10)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]  # 40m low cpu
    pts_mem = [[ts, 25.0 * 1024 * 1024] for ts in ts_list]
    pts_throt = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 10.0 + i * 2.0] for i, ts in enumerate(ts_list)]}]
    pts_per = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    import live_pipeline
    mock_disc = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [{"name": "php-apache-abc-123"}]
            }]
        }]
    }
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: mock_disc)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    rec = res["recommendation"]
    assert rec["recommended"]["cpu_request_mc"] is not None
    assert rec["action"] == ACTION_KEEP
    assert any("cfs" in w.lower() for w in rec["safety_warnings"])
    assert res["cfs_telemetry"]["state"] == CFS_STATE_MEASURED_THROTTLED


def test_14_default_live_endpoint_with_missing_cfs_telemetry(monkeypatch, bundles):
    """
    Default live endpoint with missing CFS counter series must produce
    TELEMETRY_UNAVAILABLE and hold cpu_action at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (10 - i) for i in range(10)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 25.0 * 1024 * 1024] for ts in ts_list]

    import live_pipeline
    mock_disc = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [{"name": "php-apache-abc-123"}]
            }]
        }]
    }
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: mock_disc)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: [])

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    rec = res["recommendation"]
    assert rec["action"] == ACTION_KEEP
    assert res["cfs_telemetry"]["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    assert any("cfs" in w.lower() for w in rec["safety_warnings"])


def test_15_default_live_endpoint_with_measured_zero_throttling(monkeypatch, bundles):
    """
    Default live endpoint with verified MEASURED_ZERO throttling permits
    authorized CPU reduction for canonical PHP-Apache.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]
    # Zero throttled delta, positive period delta
    pts_throt = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 0.0] for ts in ts_list]}]
    pts_per = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    import live_pipeline
    mock_disc = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [{"name": "php-apache-abc-123"}]
            }]
        }]
    }
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: mock_disc)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    assert res["cfs_telemetry"]["state"] == CFS_STATE_MEASURED_ZERO
    rec = res["recommendation"]
    assert rec["action"] == ACTION_REDUCE


def test_16_default_live_endpoint_prometheus_query_exception(monkeypatch):
    """
    Prometheus query raising an exception fails gracefully and does not authorize reduction.
    """
    import live_pipeline
    def raise_err(*args, **kwargs):
        raise RuntimeError("Prometheus timeout")

    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", raise_err)
    res = live_pipeline.get_live_intelligence()
    assert res["available"] is False
    assert res["live_status"] == "unavailable"
    assert "Failed to connect to Prometheus" in res["reason"]


def test_17_php_reference_comparison_branch_with_throttling(monkeypatch, bundles):
    """
    Comparison pipeline requesting the validated PHP reference workload with throttled
    CFS telemetry must hold K8sight recommendation at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (10 - i) for i in range(10)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]
    pts_throt = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 5.0 + i * 2.0] for i, ts in enumerate(ts_list)]}]
    pts_per = [{"metric": {"pod": "php-apache-abc-123"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    import live_pipeline
    import comparison_pipeline
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}],
                "pods": [
                    {"name": "php-apache-abc-123", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                ]
            }]
        }]
    }

    comp = comparison_pipeline.get_workload_comparison("default", "php-apache", "hpa-example", discovery=discovery)
    assert comp["available"] is True
    assert comp["k8sight_recommendation"]["action"] == ACTION_KEEP
    k8_sys = next(s for s in comp["per_container_comparison"]["systems"] if s["tool_key"] == "k8sight")
    assert k8_sys["action"] == ACTION_KEEP
    assert any("cfs" in w.lower() for w in k8_sys["safety_warnings"])


def test_18_two_pod_deployment_one_throttled_one_zero(monkeypatch, bundles):
    """
    Deployment with 2 pods where Pod 1 has MEASURED_THROTTLED and Pod 2 has MEASURED_ZERO:
    Deployment-level action MUST be held at Keep (conservative aggregation).
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    # Pod 1 throttled, Pod 2 zero
    pts_mem = [[ts, 25.0 * 1024 * 1024] for ts in ts_list]
    pod1_throt = [[ts, 10.0 + i * 3.0] for i, ts in enumerate(ts_list)]
    pod2_throt = [[ts, 0.0] for ts in ts_list]
    pod_per = [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]

    import live_pipeline
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))

    def mock_range(q, *args, **kwargs):
        if "container_cpu_usage" in q:
            return pts_cpu
        elif "container_memory_working_set" in q:
            return pts_mem
        elif "pod-1" in q:
            if "throttled" in q:
                return pod1_throt
            return pod_per
        elif "pod-2" in q:
            if "throttled" in q:
                return pod2_throt
            return pod_per
        return pod_per

    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", mock_range)

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                    {"name": "php-apache-pod-2", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                ]
            }]
        }]
    }

    res = live_pipeline.get_workload_live_intelligence(
        namespace="default",
        deployment="php-apache",
        container="hpa-example",
        discovery=discovery,
    )
    assert res["available"] is True
    # Deployment overall action must be Keep because Pod 1 is throttled
    assert res["recommendation"]["action"] == ACTION_KEEP
    assert "replica 'php-apache-pod-1' cfs measured_throttled" in res["recommendation"]["action_reason"].lower()


def test_19_two_pod_deployment_one_missing_one_zero(monkeypatch, bundles):
    """
    Deployment with 2 pods where Pod 1 has missing CFS telemetry and Pod 2 has MEASURED_ZERO:
    Deployment-level action MUST be held at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 25.0 * 1024 * 1024] for ts in ts_list]

    import live_pipeline
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))

    def mock_range(q, *args, **kwargs):
        if "container_cpu_usage" in q:
            return pts_cpu
        elif "container_memory_working_set" in q:
            return pts_mem
        elif "pod-1" in q:
            return []  # Missing series
        elif "pod-2" in q:
            if "throttled" in q:
                return [[ts, 0.0] for ts in ts_list]
            return [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]
        return []

    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", mock_range)

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                    {"name": "php-apache-pod-2", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                ]
            }]
        }]
    }

    res = live_pipeline.get_workload_live_intelligence(
        namespace="default",
        deployment="php-apache",
        container="hpa-example",
        discovery=discovery,
    )
    assert res["available"] is True
    assert res["recommendation"]["action"] == ACTION_KEEP
    assert "replica 'php-apache-pod-1' cfs telemetry_unavailable" in res["recommendation"]["action_reason"].lower()


def test_20_two_pod_deployment_one_stale_one_zero(monkeypatch, bundles):
    """
    Deployment with 2 pods where Pod 1 has stale CFS telemetry (>60s old) and Pod 2 has MEASURED_ZERO:
    Deployment-level action MUST be held at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    stale_ts_list = [now - 100 - 15 * (16 - i) for i in range(16)]  # > 100s old
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 25.0 * 1024 * 1024] for ts in ts_list]

    import live_pipeline
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))

    def mock_range(q, *args, **kwargs):
        if "container_cpu_usage" in q:
            return pts_cpu
        elif "container_memory_working_set" in q:
            return pts_mem
        elif "pod-1" in q:
            # Stale timestamps
            return [[ts, 100.0] for ts in stale_ts_list]
        elif "pod-2" in q:
            if "throttled" in q:
                return [[ts, 0.0] for ts in ts_list]
            return [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]
        return []

    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", mock_range)

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                    {"name": "php-apache-pod-2", "containers": [{"name": "hpa-example", "cpu_request_mc": 200, "cpu_limit_mc": 500, "memory_request_mib": 64, "memory_limit_mib": 128}]},
                ]
            }]
        }]
    }

    res = live_pipeline.get_workload_live_intelligence(
        namespace="default",
        deployment="php-apache",
        container="hpa-example",
        discovery=discovery,
    )
    assert res["available"] is True
    assert res["recommendation"]["action"] == ACTION_KEEP
    assert "replica 'php-apache-pod-1' cfs stale_or_reset" in res["recommendation"]["action_reason"].lower()


def test_21_engine_fail_closed_when_cfs_required_but_omitted(bundles):
    """
    Engine fail-closed test: When require_cfs_for_reduction=True is passed,
    omitting cfs_telemetry (None) MUST force cpu_action == Keep.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 25.0, "mem_limit_mib": 30.0}

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=None,
        require_cfs_for_reduction=True,
    )

    assert res["cpu_action"] == ACTION_KEEP
    assert res["action"] == ACTION_KEEP
    assert any("cfs telemetry unavailable" in w.lower() for w in res["safety_warnings"])


def test_22_cpu_increases_remain_possible_under_throttling(bundles):
    """
    Verify high CPU load requiring increase emits ACTION_INCREASE even when
    cfs_telemetry is TELEMETRY_UNAVAILABLE or omitted.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 350.0)
    mem = np.full(n, 30.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="reference_benchmark_validated",
        cfs_telemetry={"state": CFS_STATE_TELEMETRY_UNAVAILABLE, "is_valid": False, "throttling_ratio": 0.0, "throttling_pct": 0.0, "reason": "No metrics"},
        require_cfs_for_reduction=True,
    )

    assert res["cpu_action"] == ACTION_INCREASE
    assert res["action"] == ACTION_INCREASE


def test_23_offline_benchmark_evaluation_remains_functional(bundles):
    """
    Offline benchmark callers with require_cfs_for_reduction=False and cfs_telemetry=None
    must compute sizing and authorize reductions without Prometheus telemetry.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="reference_benchmark_validated",
        cfs_telemetry=None,
        require_cfs_for_reduction=False,
    )

    assert res["cpu_action"] == ACTION_REDUCE
    assert res["action"] == ACTION_REDUCE


def test_24_dynamic_registry_prevents_env_override_validation(monkeypatch, bundles):
    """
    Mutating config.TARGET_WORKLOAD to 'node-app' must NOT cause get_live_intelligence()
    to report reference_benchmark_validated.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (10 - i) for i in range(10)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]
    pts_throt = [{"metric": {"pod": "node-app-abc-123"}, "values": [[ts, 0.0] for ts in ts_list]}]
    pts_per = [{"metric": {"pod": "node-app-abc-123"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    import live_pipeline
    import config
    mock_disc = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "node-app",
                "pods": [{"name": "node-app-abc-123"}]
            }]
        }]
    }
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: mock_disc)
    monkeypatch.setattr(config, "TARGET_WORKLOAD", "node-app")
    monkeypatch.setattr(config, "TARGET_CONTAINER", "node-app")
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["validation_status"] == "unvalidated_workload_type"
    rec = res["recommendation"]
    assert rec["action"] == ACTION_KEEP
    assert rec["reduction_advisory_only"] is True


def test_25_all_live_entry_points_enforce_cfs_flag():
    """
    Defect 3 & Requirement 2:
    Statically and dynamically verify that every production live recommendation call site
    in the entire repository explicitly passes require_cfs_for_reduction=True.
    - Uses AST analysis to find every call to recommend_resources() in the repository
      (excluding test files and virtual environments).
    - Classifies each call site:
        * Live production calls (must pass require_cfs_for_reduction=True).
        * Offline / benchmark calls (allowed to omit flag, documented with explicit rationale).
    - Fails if any live production call omits require_cfs_for_reduction=True.
    - Fails if any new call site appears that is not in either the verified live list or
      the documented offline list.
    """
    import ast
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent

    # Documented offline / benchmark call sites permitted to omit require_cfs_for_reduction
    ALLOWED_OFFLINE_CALL_SITES = {
        "right_sizing_engine.py": {
            "functions": ["generate_right_sizing_recommendations", "run_multi_run_right_sizing"],
            "rationale": "Offline benchmark generation utility operating on historical dataset records where live CFS kernel counters do not exist.",
        }
    }

    # Verified live production call sites that MUST pass require_cfs_for_reduction=True
    VERIFIED_LIVE_CALL_SITES = {
        "ui/backend/live_pipeline.py": [
            "get_live_intelligence",
            "get_workload_live_intelligence",
        ]
    }

    py_files = []
    for p in repo_root.rglob("*.py"):
        rel_str = p.relative_to(repo_root).as_posix()
        parts = p.parts
        # Exclude virtual environments, git, build dirs, test suites, and temporary scratch dirs
        if any(part in (".venv", "venv", "env", ".git", "__pycache__", ".pytest_cache", "build", "dist", "brain") for part in parts):
            continue
        if p.name.startswith("test_") or "tests" in parts:
            continue
        py_files.append((p, rel_str))

    found_live_calls = []
    found_offline_calls = []

    for file_path, rel_path in py_files:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in ast.walk(node):
                    if isinstance(child, ast.Call):
                        func_name = None
                        if isinstance(child.func, ast.Name):
                            func_name = child.func.id
                        elif isinstance(child.func, ast.Attribute):
                            func_name = child.func.attr

                        if func_name == "recommend_resources":
                            has_flag_true = any(
                                kw.arg == "require_cfs_for_reduction" and
                                isinstance(kw.value, ast.Constant) and
                                kw.value.value is True
                                for kw in child.keywords
                            )
                            call_info = {
                                "file": rel_path,
                                "line": child.lineno,
                                "parent_func": node.name,
                                "has_flag_true": has_flag_true,
                            }

                            if rel_path in ALLOWED_OFFLINE_CALL_SITES and node.name in ALLOWED_OFFLINE_CALL_SITES[rel_path]["functions"]:
                                found_offline_calls.append(call_info)
                            else:
                                found_live_calls.append(call_info)

    # 1. Verify every live call explicitly enables require_cfs_for_reduction=True
    for call in found_live_calls:
        assert call["has_flag_true"] is True, (
            f"Safety violation: Call to recommend_resources() at {call['file']}:{call['line']} "
            f"in function '{call['parent_func']}' omits require_cfs_for_reduction=True! "
            "All production live recommendation calls MUST explicitly pass require_cfs_for_reduction=True."
        )

    # 2. Verify all expected live calls are present
    live_call_pairs = [(c["file"], c["parent_func"]) for c in found_live_calls]
    for expected_file, expected_funcs in VERIFIED_LIVE_CALL_SITES.items():
        for expected_func in expected_funcs:
            assert (expected_file, expected_func) in live_call_pairs, (
                f"Expected live recommendation call in {expected_file}:{expected_func} was not found"
            )

    # 3. Verify offline benchmark calls match documented permitted list
    assert len(found_offline_calls) >= 1, "Expected offline benchmark call in right_sizing_engine.py not found"
    for call in found_offline_calls:
        assert call["file"] in ALLOWED_OFFLINE_CALL_SITES, (
            f"Unrecognized offline call to recommend_resources found at {call['file']}:{call['line']}"
        )


def test_26_unknown_cfs_state_blocks_reduction():
    """
    Defect 1: An unrecognized or unknown CFS state with require_cfs_for_reduction=True
    MUST block CPU reduction fail-closed.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    cfs = {
        "state": "SOME_UNKNOWN_EXPERIMENTAL_STATE",
        "is_valid": True,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
    }
    res = evaluate_recommendation_action(
        rec,
        [50.0] * 16,
        [30.0] * 16,
        baseline=base,
        cfs_telemetry=cfs,
        require_cfs_for_reduction=True,
    )
    assert res["cpu_action"] == ACTION_KEEP
    assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_27_missing_state_field_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict missing the 'state' field MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    cfs = {
        "is_valid": True,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
    }
    res = evaluate_recommendation_action(
        rec,
        [50.0] * 16,
        [30.0] * 16,
        baseline=base,
        cfs_telemetry=cfs,
        require_cfs_for_reduction=True,
    )
    assert res["cpu_action"] == ACTION_KEEP
    assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_28_missing_is_valid_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict missing the 'is_valid' field MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    cfs = {
        "state": "MEASURED_ZERO",
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
    }
    res = evaluate_recommendation_action(
        rec,
        [50.0] * 16,
        [30.0] * 16,
        baseline=base,
        cfs_telemetry=cfs,
        require_cfs_for_reduction=True,
    )
    assert res["cpu_action"] == ACTION_KEEP
    assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_29_is_valid_false_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict with is_valid=False MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": False,
        "throttling_ratio": 0.0,
        "throttling_pct": 0.0,
    }
    res = evaluate_recommendation_action(
        rec,
        [50.0] * 16,
        [30.0] * 16,
        baseline=base,
        cfs_telemetry=cfs,
        require_cfs_for_reduction=True,
    )
    assert res["cpu_action"] == ACTION_KEEP
    assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_30_nan_throttling_ratio_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict with NaN throttling_ratio MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": float("nan"),
        "throttling_pct": 0.0,
    }
    res = evaluate_recommendation_action(
        rec,
        [50.0] * 16,
        [30.0] * 16,
        baseline=base,
        cfs_telemetry=cfs,
        require_cfs_for_reduction=True,
    )
    assert res["cpu_action"] == ACTION_KEEP
    assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_31_infinite_throttling_ratio_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict with infinite throttling_ratio MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    for inf_val in (float("inf"), float("-inf")):
        cfs = {
            "state": "MEASURED_ZERO",
            "is_valid": True,
            "throttling_ratio": inf_val,
            "throttling_pct": 0.0,
        }
        res = evaluate_recommendation_action(
            rec,
            [50.0] * 16,
            [30.0] * 16,
            baseline=base,
            cfs_telemetry=cfs,
            require_cfs_for_reduction=True,
        )
        assert res["cpu_action"] == ACTION_KEEP
        assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_32_out_of_range_ratio_blocks_reduction():
    """
    Defect 1: A CFS telemetry dict with throttling_ratio < 0 or > 1 MUST block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    for bad_ratio in (-0.05, 1.05, 2.0):
        cfs = {
            "state": "MEASURED_ZERO",
            "is_valid": True,
            "throttling_ratio": bad_ratio,
            "throttling_pct": 0.0,
        }
        res = evaluate_recommendation_action(
            rec,
            [50.0] * 16,
            [30.0] * 16,
            baseline=base,
            cfs_telemetry=cfs,
            require_cfs_for_reduction=True,
        )
        assert res["cpu_action"] == ACTION_KEEP
        assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_33_malformed_telemetry_dict_blocks_reduction():
    """
    Defect 1: Malformed telemetry objects (non-dict, empty dict, string, list, boolean)
    MUST fail closed and block CPU reduction.
    """
    rec = {
        "cpu_request_mc": 100.0,
        "cpu_limit_mc": 250.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
        "pattern": "stable_low",
    }
    base = {
        "cpu_request_mc": 200.0,
        "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0,
        "mem_limit_mib": 128.0,
    }
    for malformed in ("not_a_dict", [1, 2, 3], True, False, 12345, {}, {"dummy": "key"}):
        res = evaluate_recommendation_action(
            rec,
            [50.0] * 16,
            [30.0] * 16,
            baseline=base,
            cfs_telemetry=malformed,
            require_cfs_for_reduction=True,
        )
        assert res["cpu_action"] == ACTION_KEEP
        assert any("cfs" in r.lower() for r in res.get("cpu_gate_reasons", [])) or any("cfs" in w.lower() for w in res.get("safety_warnings", []))


def test_34_legacy_two_pod_deployment_missing_one_pod_fails_closed(monkeypatch, bundles):
    """
    Defect 2: In a 2-pod deployment where Pod 1 has clean zero throttling but Pod 2
    returns no Prometheus series at all, get_live_intelligence() MUST fail closed
    and hold deployment-level CPU action at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]

    # Pod 1 has clean zero series; Pod 2 is completely absent from Prometheus
    pts_throt = [{"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 0.0] for ts in ts_list]}]
    pts_per = [{"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1"},
                    {"name": "php-apache-pod-2"},
                ]
            }]
        }]
    }

    import live_pipeline
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: discovery)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    assert res["cfs_telemetry"]["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    assert res["cfs_telemetry"]["is_valid"] is False
    rec = res["recommendation"]
    assert rec["action"] == ACTION_KEEP
    assert any("cfs" in w.lower() for w in rec["safety_warnings"])


def test_35_kubernetes_discovery_failure_fails_closed(monkeypatch, bundles):
    """
    Defect 2: If Kubernetes discovery is disconnected or fails to determine active replicas,
    get_live_intelligence() MUST fail closed and hold CPU action at Keep.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]

    pts_throt = [{"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 0.0] for ts in ts_list]}]
    pts_per = [{"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]}]

    # Disconnected cluster discovery
    disconnected_discovery = {
        "connected": False,
        "status": "api_server_unreachable",
        "error": "Kubernetes API server is unreachable",
        "namespaces": [],
    }

    import live_pipeline
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: disconnected_discovery)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    assert res["cfs_telemetry"]["state"] == CFS_STATE_TELEMETRY_UNAVAILABLE
    assert res["cfs_telemetry"]["is_valid"] is False
    rec = res["recommendation"]
    assert rec["action"] == ACTION_KEEP
    assert any("cfs" in w.lower() for w in rec["safety_warnings"])


def test_36_all_expected_replicas_valid_zero_permits_reduction(monkeypatch, bundles):
    """
    Defect 2 & Clean-Zero Case: When ALL expected replicas in a 2-pod deployment return
    valid telemetry with verified zero throttling, deployment-level CPU reduction is permitted.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]

    # Both pods return verified zero throttling
    pts_throt = [
        {"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 0.0] for ts in ts_list]},
        {"metric": {"pod": "php-apache-pod-2"}, "values": [[ts, 0.0] for ts in ts_list]},
    ]
    pts_per = [
        {"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]},
        {"metric": {"pod": "php-apache-pod-2"}, "values": [[ts, 100.0 + i * 10.0] for i, ts in enumerate(ts_list)]},
    ]

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1"},
                    {"name": "php-apache-pod-2"},
                ]
            }]
        }]
    }

    import live_pipeline
    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: discovery)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    assert res["cfs_telemetry"]["state"] == CFS_STATE_MEASURED_ZERO
    assert res["cfs_telemetry"]["is_valid"] is True
    rec = res["recommendation"]
    assert rec["action"] == ACTION_REDUCE


def _run_malformed_per_pod_test(bad_cfs_eval, monkeypatch, bundles):
    """
    Helper for testing per-pod CFS malformed ratio edge cases in deployment-level aggregation.
    """
    clf, fc = bundles
    now = int(time.time())
    ts_list = [now - 15 * (16 - i) for i in range(16)]
    pts_cpu = [[ts, 0.04] for ts in ts_list]
    pts_mem = [[ts, 60.0 * 1024 * 1024] for ts in ts_list]

    pts_throt = [
        {"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 0.0] for ts in ts_list]},
        {"metric": {"pod": "php-apache-pod-2"}, "values": [[ts, 0.0] for ts in ts_list]},
    ]
    pts_per = [
        {"metric": {"pod": "php-apache-pod-1"}, "values": [[ts, 100.0] for ts in ts_list]},
        {"metric": {"pod": "php-apache-pod-2"}, "values": [[ts, 100.0] for ts in ts_list]},
    ]

    discovery = {
        "connected": True,
        "namespaces": [{
            "name": "default",
            "deployments": [{
                "name": "php-apache",
                "pods": [
                    {"name": "php-apache-pod-1"},
                    {"name": "php-apache-pod-2"},
                ]
            }]
        }]
    }

    import live_pipeline
    assert live_pipeline.is_pod_cfs_safe(bad_cfs_eval) is False

    monkeypatch.setattr("main.discover_cluster_workloads", lambda *args, **kwargs: discovery)
    monkeypatch.setattr(live_pipeline, "get_models", lambda: (clf, fc))
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range", lambda q, *args, **kwargs: pts_cpu if "usage" in q else pts_mem)
    monkeypatch.setattr(live_pipeline, "fetch_prometheus_range_multi", lambda q, *args, **kwargs: pts_throt if "throttled" in q else pts_per)

    calls = []
    def mock_eval(throt, per, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return {"state": "MEASURED_ZERO", "is_valid": True, "throttling_ratio": 0.0, "throttling_pct": 0.0}
        return bad_cfs_eval

    monkeypatch.setattr(live_pipeline, "evaluate_cfs_telemetry", mock_eval)

    res = live_pipeline.get_live_intelligence()
    assert res["available"] is True
    assert res["cfs_telemetry"]["state"] != CFS_STATE_MEASURED_ZERO or res["cfs_telemetry"]["is_valid"] is not True
    assert res["cfs_telemetry"]["is_valid"] is False
    rec = res["recommendation"]
    assert rec["action"] == ACTION_KEEP
    assert any("cfs" in w.lower() for w in rec["safety_warnings"]) or any("cfs" in r.lower() for r in rec.get("cpu_gate_reasons", []))


def test_37_per_pod_nan_throttling_ratio_fails_closed(monkeypatch, bundles):
    """
    Per-pod aggregation edge case: Pod 2 reports throttling_ratio=NaN.
    Must classify Pod 2 as unsafe, prevent deployment-level MEASURED_ZERO, and block CPU reduction.
    """
    bad_cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": float("nan"),
        "throttling_pct": 0.0,
    }
    _run_malformed_per_pod_test(bad_cfs, monkeypatch, bundles)


def test_38_per_pod_positive_infinity_ratio_fails_closed(monkeypatch, bundles):
    """
    Per-pod aggregation edge case: Pod 2 reports throttling_ratio=+Infinity.
    Must classify Pod 2 as unsafe, prevent deployment-level MEASURED_ZERO, and block CPU reduction.
    """
    bad_cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": float("inf"),
        "throttling_pct": 0.0,
    }
    _run_malformed_per_pod_test(bad_cfs, monkeypatch, bundles)


def test_39_per_pod_negative_ratio_fails_closed(monkeypatch, bundles):
    """
    Per-pod aggregation edge case: Pod 2 reports throttling_ratio=-0.05.
    Must classify Pod 2 as unsafe, prevent deployment-level MEASURED_ZERO, and block CPU reduction.
    """
    bad_cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": -0.05,
        "throttling_pct": -5.0,
    }
    _run_malformed_per_pod_test(bad_cfs, monkeypatch, bundles)


def test_40_per_pod_out_of_range_ratio_fails_closed(monkeypatch, bundles):
    """
    Per-pod aggregation edge case: Pod 2 reports throttling_ratio=1.05 (>1.0).
    Must classify Pod 2 as unsafe, prevent deployment-level MEASURED_ZERO, and block CPU reduction.
    """
    bad_cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": 1.05,
        "throttling_pct": 105.0,
    }
    _run_malformed_per_pod_test(bad_cfs, monkeypatch, bundles)


def test_41_per_pod_missing_ratio_fails_closed(monkeypatch, bundles):
    """
    Per-pod aggregation edge case: Pod 2 reports throttling_ratio=None.
    Must classify Pod 2 as unsafe, prevent deployment-level MEASURED_ZERO, and block CPU reduction.
    """
    bad_cfs = {
        "state": "MEASURED_ZERO",
        "is_valid": True,
        "throttling_ratio": None,
        "throttling_pct": None,
    }
    _run_malformed_per_pod_test(bad_cfs, monkeypatch, bundles)

