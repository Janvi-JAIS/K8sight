import numpy as np
import pytest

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


def test_unvalidated_workload_blocks_reduce_and_marks_advisory(bundles):
    """
    CHANGE 1: An unvalidated workload with low idle/stable load that would otherwise
    qualify for Reduce must:
    1. Retain current allocation (action == Keep).
    2. Mark candidate_action == Reduce and reduction_advisory_only == True.
    3. Retain cpu_action == Keep and mem_action == Keep.
    4. Preserve original numerical sizing values for transparency.
    5. State in action_reason that candidate reduction is advisory only.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 20.0)  # Low load (20m << 200m)
    mem = np.full(n, 25.0)  # Low load (25Mi << 64Mi)

    # 1. Test unvalidated workload
    res_unvalidated = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="unvalidated_workload_type",
    )

    assert res_unvalidated["action"] == ACTION_KEEP, f"Unvalidated workload must produce Keep, got {res_unvalidated['action']}"
    assert res_unvalidated["cpu_action"] == ACTION_KEEP
    assert res_unvalidated["mem_action"] == ACTION_KEEP
    assert res_unvalidated["reduction_advisory_only"] is True
    assert res_unvalidated["candidate_action"] == ACTION_REDUCE
    assert res_unvalidated["cpu_candidate_action"] == ACTION_REDUCE
    assert res_unvalidated["mem_candidate_action"] == ACTION_REDUCE
    # Verify original numerical sizing is preserved
    assert res_unvalidated["cpu_request_mc"] < STATIC_CPU_REQUEST_MC
    assert res_unvalidated["mem_request_mib"] < STATIC_MEM_REQUEST_MIB
    # Verify advisory warning is recorded
    assert any("advisory only" in w.lower() for w in res_unvalidated["safety_warnings"])
    assert "advisory only" in res_unvalidated["action_reason"].lower()


def test_validated_workload_preserves_authorized_reduce(bundles):
    """
    Verify PHP-Apache (reference_benchmark_validated) retains its validated authority
    to emit an authorized Reduce action when all safety gates pass.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 40.0)
    mem = np.full(n, 20.0)

    # Default / reference_benchmark_validated
    res_validated = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="reference_benchmark_validated",
    )

    assert res_validated["action"] == ACTION_REDUCE
    assert res_validated["cpu_action"] == ACTION_REDUCE
    assert res_validated["mem_action"] == ACTION_REDUCE
    assert res_validated["reduction_advisory_only"] is False


def test_unvalidated_workload_allows_actionable_increase(bundles):
    """
    Verify that an unvalidated workload experiencing high load or limit exceedances
    is still authorized to recommend Increase as an actionable recommendation.
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 400.0)  # High load (400m > 200m request)
    mem = np.full(n, 50.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
        validation_status="unvalidated_workload_type",
    )

    assert res["action"] == ACTION_INCREASE
    assert res["cpu_action"] == ACTION_INCREASE
    assert res["reduction_advisory_only"] is False


def test_terminology_in_action_reasons(bundles):
    """
    CHANGE 2: Verify terminology updates in action reasons and warnings:
    - Limit exceedance proxy on baseline limit (with throttling proxy indicator)
    - Memory limit exceedance proxy
    - Window-vote agreement
    """
    clf, fc = bundles
    n = 20
    cpu = np.full(n, 150.0)
    cpu[-2:] = 550.0  # limit exceedance
    mem = np.full(n, 40.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=clf,
        forecaster_bundle=fc,
    )

    assert res["action"] == ACTION_INCREASE
    assert "limit-exceedance proxy" in res["action_reason"].lower()


def test_live_pipeline_unvalidated_workload_keeps_baseline():
    """
    CHANGE 1 in live_pipeline:
    When get_workload_live_intelligence evaluates an unvalidated workload (e.g. Node.js),
    it must return overall_action == 'Keep', reduction_advisory_only == True,
    candidate_action == 'Reduce', and preserve envelope numbers.
    """
    import sys
    sys.path.insert(0, "ui/backend")
    import live_pipeline

    # Mock fetch_prometheus_range to return low idle traffic (2.8m CPU, 28MiB RAM)
    pts = [[1000 + i * 15, "0.0028"] for i in range(20)]
    pts_mem = [[1000 + i * 15, str(28 * 1024 * 1024)] for i in range(20)]

    orig_fetch = live_pipeline.fetch_prometheus_range
    def mock_fetch(q, s, e, step=15):
        if "container_cpu" in q:
            return pts
        return pts_mem

    live_pipeline.fetch_prometheus_range = mock_fetch
    try:
        # Mock discovery for validation/node-app
        mock_discovery = {
            "connected": True,
            "namespaces": [{
                "name": "validation",
                "deployments": [{
                    "name": "node-app",
                    "namespace": "validation",
                    "pods": [{
                        "name": "node-app-xxxx-yyyy",
                        "phase": "Running",
                        "containers": [{
                            "name": "node-server",
                            "cpu_request_mc": 100.0,
                            "cpu_limit_mc": 200.0,
                            "memory_request_mib": 64.0,
                            "memory_limit_mib": 128.0,
                        }]
                    }],
                }]
            }]
        }
        res = live_pipeline.get_workload_live_intelligence(
            namespace="validation",
            deployment="node-app",
            container="node-server",
            discovery=mock_discovery,
        )

        assert res["available"] is True
        assert res["validation_status"] == "unvalidated_workload_type"
        rec = res["recommendation"]
        # Must NOT be authorized Reduce:
        assert rec["action"] == "Keep", f"Action should be Keep, got {rec['action']}"
        assert rec["reduction_advisory_only"] is True
        assert rec["candidate_action"] == "Reduce"
        assert rec["cpu_candidate_action"] == "Reduce"
        assert rec["mem_candidate_action"] == "Reduce"
        # Numerical values must be preserved:
        assert rec["recommended"]["cpu_request_mc"] < 100.0
        assert rec["recommended"]["memory_request_mib"] < 64.0
        assert "advisory only" in rec["action_reason"].lower()
    finally:
        live_pipeline.fetch_prometheus_range = orig_fetch


def test_live_pipeline_prometheus_failure_vs_insufficient_samples():
    """
    CHANGE 3 in live_pipeline:
    Distinguish prometheus_unavailable from incomplete_pod_telemetry (< 8 samples).
    """
    import sys
    sys.path.insert(0, "ui/backend")
    import live_pipeline

    orig_fetch = live_pipeline.fetch_prometheus_range

    mock_discovery = {
        "connected": True,
        "namespaces": [{
            "name": "validation",
            "deployments": [{
                "name": "node-app",
                "namespace": "validation",
                "pods": [{
                    "name": "node-app-xxxx-yyyy",
                    "phase": "Running",
                    "containers": [{
                        "name": "node-server",
                        "cpu_request_mc": 100.0,
                        "cpu_limit_mc": 200.0,
                        "memory_request_mib": 64.0,
                        "memory_limit_mib": 128.0,
                    }]
                }],
            }]
        }]
    }

    # Case A: Prometheus throws connection error
    def mock_fetch_err(q, s, e, step=15):
        raise ConnectionRefusedError("Connection refused to Prometheus")

    live_pipeline.fetch_prometheus_range = mock_fetch_err
    try:
        res = live_pipeline.get_workload_live_intelligence(
            namespace="validation",
            deployment="node-app",
            container="node-server",
            discovery=mock_discovery,
        )
        assert res["available"] is False
        assert res["live_status"] == "prometheus_unavailable"
        assert "Prometheus unavailable" in res["reason"]
        assert res["recommendation"] is None
    finally:
        live_pipeline.fetch_prometheus_range = orig_fetch

    # Case B: Prometheus responds successfully, but has only 3 samples (< 8)
    few_pts = [[1000 + i * 15, "0.0028"] for i in range(3)]
    def mock_fetch_few(q, s, e, step=15):
        return few_pts

    live_pipeline.fetch_prometheus_range = mock_fetch_few
    try:
        res = live_pipeline.get_workload_live_intelligence(
            namespace="validation",
            deployment="node-app",
            container="node-server",
            discovery=mock_discovery,
        )
        assert res["available"] is False
        assert res["live_status"] == "incomplete_pod_telemetry"
        assert "< 8 samples" in res["reason"]
        assert res["recommendation"] is None
    finally:
        live_pipeline.fetch_prometheus_range = orig_fetch
