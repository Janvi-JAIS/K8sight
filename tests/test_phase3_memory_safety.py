"""
K8sight Phase 3: Memory Safety Unit Tests

Tests:
1. Memory headroom floor:
   - Recommended memory limit must be at least 1.5x observed maximum memory.
   - Recommended memory limit must never be below the maximum window-mean observed across patterns.
   - 25 MiB limit is strictly rejected when window means reach 30-40 MiB.
2. Minimum observation window:
   - Memory reduction requires at least MIN_SAMPLES_FOR_MEM_REDUCE (20 samples, 5 minutes at 15s).
   - Traces with < 20 samples have memory reduction blocked and held at Keep.
3. Fail-closed reduction gate for OOM and container restarts:
   - Missing OOM telemetry blocks reduction when require_oom_for_reduction=True.
   - Telemetry marked unavailable/invalid blocks reduction.
   - Unclean termination (e.g. OOMKilled, Error) blocks reduction.
   - Positive restart counts (restart_count > 0) block reduction.
   - Clean OOM telemetry with zero restarts permits reduction on well-observed stable workloads.
"""

import sys
import numpy as np
import pytest
from pathlib import Path

# Ensure ui/backend is in sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent / "ui" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
    MIN_SAMPLES_FOR_MEM_REDUCE,
    PHP_APACHE_MAX_WINDOW_MEAN_MIB,
)
from forecast_workload import load_classifier_bundle, load_forecaster_bundle


@pytest.fixture(scope="module")
def bundles():
    return load_classifier_bundle(), load_forecaster_bundle()


# ----------------------------------------------------------------------
# 1. Memory Headroom Floor & 25 MiB Limit Rejection Tests
# ----------------------------------------------------------------------

def test_25mib_limit_rejected_when_window_means_reach_30_40_mib(bundles):
    """
    Historical PHP-Apache observations previously produced a 25 MiB limit
    (18.89 MiB peak * 1.30 = 24.55 -> rounded to 25 MiB).
    Under Phase 3, this unsafe 25 MiB limit must be rejected because:
    1. 1.5x headroom floor: 18.89 * 1.5 = 28.33 -> at least 30 MiB.
    2. Cross-pattern window-mean floor: php-apache window means reach 30-40 MiB,
       so limit must never be below 35-40 MiB.
    """
    clf, fc = bundles
    n = 21
    cpu = np.full(n, 400.0)
    # Observed memory typical of php-apache stable run (peaking at 18.89 MiB)
    mem = np.linspace(18.0, 18.89, n)

    # 1. Recommend with php-apache baseline (64Mi req / 128Mi lim)
    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        workload_name="php-apache",
    )

    # Must strictly reject 25 MiB limit
    assert res["mem_limit_mib"] > 25, f"25 MiB memory limit must be rejected, got {res['mem_limit_mib']}"
    assert res["mem_limit_mib"] >= 35, f"Memory limit must be at least 35-40 MiB floor, got {res['mem_limit_mib']}"
    assert res["mem_limit_mib"] >= res["memory_historical_percentiles_mib"]["max"] * 1.5


def test_custom_max_window_mean_floor(bundles):
    """Explicitly configured max_observed_window_mean_mib must enforce a strict floor."""
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 300.0)
    mem = np.full(n, 20.0)  # max is 20.0, 1.5x is 30.0

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        max_observed_window_mean_mib=40.0,
    )

    assert res["mem_limit_mib"] >= 40.0
    assert res["mem_limit_mib"] % 5 == 0


def test_memory_headroom_floor_scales_with_high_max():
    """Limit must provide at least 1.5x observed maximum memory."""
    clf = None
    fc = None
    n = 20
    cpu = np.full(n, 100.0)
    mem = np.full(n, 30.0)
    mem[-1] = 50.0  # max is 50.0

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
    )

    # 50.0 * 1.5 = 75.0 MiB
    assert res["mem_limit_mib"] >= 75.0


# ----------------------------------------------------------------------
# 2. Minimum Observation Window for Memory Reduction
# ----------------------------------------------------------------------

def test_insufficient_observation_window_blocks_memory_reduce(bundles):
    """
    Observation window shorter than MIN_SAMPLES_FOR_MEM_REDUCE (20 samples / 5 min)
    must block memory reduction, holding mem_action at Keep.
    """
    clf, fc = bundles
    # 15 samples: satisfies MIN_SAMPLES_FOR_REDUCE (12) for CPU, but < 20 for memory
    n = 15
    cpu = np.full(n, 40.0)  # Low CPU
    mem = np.full(n, 20.0)  # Low memory (qualifies for reduction if window was sufficient)

    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
    )

    # Memory reduction blocked by observation window gate
    assert res["mem_action"] == ACTION_KEEP
    assert any("observation window" in r.lower() for r in res.get("mem_gate_reasons", [])) or \
           any("observation window" in w.lower() for w in res["safety_warnings"])


def test_sufficient_observation_window_permits_memory_reduce(bundles):
    """
    Observation window with >= 20 samples permits memory reduction when load is low and stable.
    """
    clf, fc = bundles
    n = 25  # >= 20 samples
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)

    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
    )

    # With 25 samples, memory reduction is permitted
    assert res["mem_action"] == ACTION_REDUCE
    assert res["action"] == ACTION_REDUCE


# ----------------------------------------------------------------------
# 3. Fail-Closed Reduction Gate for OOM and Restarts
# ----------------------------------------------------------------------

def test_missing_oom_telemetry_blocks_reduction_when_required(bundles):
    """
    When require_oom_for_reduction=True, missing (None) oom_telemetry must
    fail-closed and block memory reduction.
    """
    clf, fc = bundles
    n = 25
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        oom_telemetry=None,
        require_oom_for_reduction=True,
    )

    assert res["mem_action"] == ACTION_KEEP
    assert any("fail-closed" in r.lower() or "missing" in r.lower() for r in res.get("mem_gate_reasons", []))
    assert any("oom" in w.lower() for w in res["safety_warnings"])


def test_invalid_or_unavailable_oom_telemetry_blocks_reduction(bundles):
    """
    oom_telemetry indicating TELEMETRY_UNAVAILABLE or is_valid=False must block reduction.
    """
    clf, fc = bundles
    n = 25
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    unavailable_oom = {
        "status": "TELEMETRY_UNAVAILABLE",
        "is_valid": False,
        "reason": "Prometheus kube-state-metrics pod status series unreachable",
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        oom_telemetry=unavailable_oom,
        require_oom_for_reduction=True,
    )

    assert res["mem_action"] == ACTION_KEEP
    assert any("unavailable" in w.lower() for w in res["safety_warnings"])


def test_unclean_oomkilled_termination_blocks_reduction(bundles):
    """
    Container last terminated reason of 'OOMKilled' must strictly block memory reduction.
    """
    clf, fc = bundles
    n = 25
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    oom_killed_telemetry = {
        "status": "OOM_DETECTED",
        "is_valid": True,
        "last_terminated_reason": "OOMKilled",
        "restart_count": 1,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        oom_telemetry=oom_killed_telemetry,
    )

    assert res["mem_action"] == ACTION_KEEP
    assert any("oomkilled" in r.lower() or "unclean" in r.lower() for r in res.get("mem_gate_reasons", []))
    assert any("oomkilled" in w.lower() or "unclean" in w.lower() for w in res["safety_warnings"])


def test_container_restarts_block_reduction(bundles):
    """
    Container restart_count > 0 must block memory reduction even if reason is not OOM.
    """
    clf, fc = bundles
    n = 25
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    restarts_telemetry = {
        "status": "RESTARTS_DETECTED",
        "is_valid": True,
        "kube_pod_container_status_last_terminated_reason": "Error",
        "kube_pod_container_status_restarts_total": 3,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        oom_telemetry=restarts_telemetry,
    )

    assert res["mem_action"] == ACTION_KEEP
    assert any("restart" in r.lower() for r in res.get("mem_gate_reasons", []))


def test_clean_oom_telemetry_permits_reduction(bundles):
    """
    Clean OOM telemetry (zero restarts, Completed termination reason) permits memory reduction.
    """
    clf, fc = bundles
    n = 25
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)
    baseline = {"cpu_request_mc": 200.0, "cpu_limit_mc": 500.0, "mem_request_mib": 64.0, "mem_limit_mib": 128.0}

    clean_telemetry = {
        "status": "CLEAN",
        "is_valid": True,
        "last_terminated_reason": "Completed",
        "restart_count": 0,
    }

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        static_baseline=baseline,
        validation_status="reference_benchmark_validated",
        oom_telemetry=clean_telemetry,
        require_oom_for_reduction=True,
    )

    assert res["mem_action"] == ACTION_REDUCE
    assert res["action"] == ACTION_REDUCE
