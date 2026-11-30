"""
Tests for K8sight right-sizing recommendation policy (Day 3).
Verifies:
1. Increase, Keep, and Reduce actions under various load conditions.
2. Safety gates inhibiting reduction on short samples, throttling, low confidence, or volatile patterns.
3. Safe failure modes when classification/forecasting fails (never producing unsafe reduction).
4. Independent memory recommendations grounded in observations without assuming CPU forecast.
5. Resource floors, rounding, and backward compatibility.
"""

import numpy as np
import pytest

from right_sizing_engine import (
    recommend_resources,
    recommend_for_pattern,
    compare_to_static,
    percentiles,
    ACTION_INCREASE,
    ACTION_KEEP,
    ACTION_REDUCE,
    STATIC_CPU_REQUEST_MC,
    STATIC_CPU_LIMIT_MC,
    STATIC_MEM_REQUEST_MIB,
    STATIC_MEM_LIMIT_MIB,
    MIN_CPU_MC,
    MIN_MEM_MIB,
    MIN_SAMPLES_FOR_REDUCE,
)
from forecast_workload import load_classifier_bundle, load_forecaster_bundle


@pytest.fixture(scope="module")
def classifier_bundle():
    return load_classifier_bundle()


@pytest.fixture(scope="module")
def forecaster_bundle():
    return load_forecaster_bundle()


def test_action_increase_on_high_load(classifier_bundle, forecaster_bundle):
    """Heavy workload (400m CPU vs 200m static request) triggers Increase."""
    n = 20
    cpu = np.full(n, 400.0)
    mem = np.full(n, 50.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_INCREASE
    assert res["cpu_action"] == ACTION_INCREASE
    assert res["cpu_request_mc"] > STATIC_CPU_REQUEST_MC
    assert "exceeds baseline" in res["action_reason"] or "throttling" in res["action_reason"]


def test_action_increase_on_throttling(classifier_bundle, forecaster_bundle):
    """Even a few samples exceeding the static CPU limit (500m) trigger Increase."""
    n = 20
    cpu = np.full(n, 150.0)
    cpu[-2:] = 550.0  # Throttling spikes above 500m limit
    mem = np.full(n, 40.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_INCREASE
    assert res["observed_metrics"]["throttle_risk_fraction"] > 0.0
    assert "throttling" in res["action_reason"].lower()


def test_action_increase_on_oom_risk(classifier_bundle, forecaster_bundle):
    """Memory exceeding static limit (128Mi) triggers Increase."""
    n = 20
    cpu = np.full(n, 100.0)
    mem = np.full(n, 50.0)
    mem[-1] = 140.0  # Exceeds 128Mi memory limit

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_INCREASE
    assert res["mem_action"] == ACTION_INCREASE
    assert res["observed_metrics"]["oom_risk_fraction"] > 0.0
    assert "oom risk" in res["action_reason"].lower()


def test_action_reduce_on_low_stable_load(classifier_bundle, forecaster_bundle):
    """Well-observed stable low-utilization workload triggers safe Reduce."""
    n = 20  # >= 12 samples required
    cpu = np.full(n, 40.0)   # Well below 200m
    mem = np.full(n, 20.0)   # Well below 64Mi

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_REDUCE
    assert res["cpu_action"] == ACTION_REDUCE
    assert res["cpu_request_mc"] < STATIC_CPU_REQUEST_MC
    assert res["cpu_limit_mc"] <= STATIC_CPU_LIMIT_MC
    assert res["observed_metrics"]["throttle_risk_fraction"] == 0.0
    assert res["observed_metrics"]["oom_risk_fraction"] == 0.0
    assert "Resource reduction safe" in res["action_reason"]


def test_action_keep_on_deadband(classifier_bundle, forecaster_bundle):
    """Workload whose recommendations fall within the deadband (-15% to +10%) triggers Keep."""
    n = 20
    # 160m CPU request with 15% margin -> ~184m -> rounded to 190m (within -15% of 200m)
    cpu = np.full(n, 160.0)
    mem = np.full(n, 52.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_KEEP
    assert "deadband" in res["action_reason"].lower() or "adequate" in res["action_reason"].lower()


def test_reduction_blocked_by_insufficient_samples(classifier_bundle, forecaster_bundle):
    """Low load with fewer than 12 samples inhibits Reduce and defaults safely to Keep."""
    n = 9  # < MIN_SAMPLES_FOR_REDUCE (12)
    cpu = np.full(n, 30.0)
    mem = np.full(n, 20.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["action"] == ACTION_KEEP
    assert any("below 12 minimum" in w or "insufficient" in w.lower() for w in res["safety_warnings"])
    assert "held at keep" in res["action_reason"].lower()


def test_reduction_blocked_by_volatile_workload():
    """Volatile workloads (e.g. spike) restrict aggressive reduction."""
    from right_sizing_engine import evaluate_recommendation_action

    rec = {
        "pattern": "spike",
        "cpu_request_mc": 50,   # -75% below 200m
        "cpu_limit_mc": 200,    # -60% below 500m
        "mem_request_mib": 25,
        "mem_limit_mib": 40,
        "cpu_forecast_mc": {"max_next_60s": 60.0},
    }
    cpu = np.full(20, 40.0)
    mem = np.full(20, 20.0)

    eval_res = evaluate_recommendation_action(rec, cpu, mem)
    # CPU action should be Keep because spike is volatile
    assert eval_res["cpu_action"] == ACTION_KEEP
    assert any("burst-prone" in w for w in eval_res["safety_warnings"])


def test_forecast_failure_fails_safely_no_reduction():
    """When forecasting/classification fails, reduction is prohibited; engine produces Keep/Increase."""
    n = 16
    cpu = np.full(n, 30.0)  # Low load that would otherwise qualify for reduction
    mem = np.full(n, 20.0)

    # Pass invalid/empty bundles to simulate model artifact failure
    res = recommend_resources(
        cpu, mem,
        classifier_bundle={"invalid": True},
        forecaster_bundle={"invalid": True},
    )

    assert res["forecast_used"] is False
    assert res["action"] != ACTION_REDUCE
    assert res["action"] == ACTION_KEEP
    assert any("failed" in w.lower() for w in res["safety_warnings"])
    assert "prohibited" in " ".join(res["safety_warnings"]).lower()


def test_short_and_mismatched_traces():
    """Trace with <4 samples or mismatched lengths raises ValueError."""
    with pytest.raises(ValueError, match="at least 4 samples"):
        recommend_resources([100.0] * 3, [50.0] * 3)

    with pytest.raises(ValueError, match="equal length"):
        recommend_resources([100.0] * 10, [50.0] * 8)


def test_memory_independent_of_cpu_forecast(classifier_bundle, forecaster_bundle):
    """Memory recommendation is grounded strictly in memory observations."""
    n = 16
    cpu = np.full(n, 100.0)
    mem = np.full(n, 40.0)

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["memory_forecast_used"] is False
    # P90 of 40 is 40.0; request = 40 * 1.15 = 46 -> rounded up to nearest 5Mi = 50Mi
    assert res["mem_request_mib"] == 50
    # Max is 40.0; with Phase 3 1.5x headroom floor: 40 * 1.50 = 60 -> rounded up to nearest 5Mi = 60Mi
    assert res["mem_limit_mib"] == 60


def test_resource_floors_and_rounding(classifier_bundle, forecaster_bundle):
    """Micro workloads enforce MIN_CPU_MC (10m) and MIN_MEM_MIB (16Mi)."""
    n = 16
    cpu = np.full(n, 1.0)   # 1m CPU
    mem = np.full(n, 2.0)   # 2Mi Memory

    res = recommend_resources(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
    )

    assert res["cpu_request_mc"] >= MIN_CPU_MC
    assert res["cpu_limit_mc"] >= MIN_CPU_MC
    assert res["mem_request_mib"] >= MIN_MEM_MIB
    assert res["mem_limit_mib"] >= MIN_MEM_MIB
    assert res["cpu_request_mc"] % 10 == 0
    assert res["mem_request_mib"] == MIN_MEM_MIB  # 16Mi floor enforced


def test_recommend_for_pattern_backward_compatibility(forecaster_bundle):
    """Existing recommend_for_pattern works and includes action and reason."""
    cpu = np.full(20, 250.0)
    mem = np.full(20, 50.0)

    rec = recommend_for_pattern("stable", cpu, mem, forecaster_bundle)
    assert "cpu_request_mc" in rec
    assert "mem_request_mib" in rec
    assert "action" in rec
    assert "action_reason" in rec
    assert rec["action"] in {ACTION_INCREASE, ACTION_KEEP, ACTION_REDUCE}


def test_compare_to_static_includes_action(forecaster_bundle):
    """Existing compare_to_static includes action and action_reason alongside verdict."""
    cpu = np.full(20, 300.0)
    mem = np.full(20, 70.0)

    rec = recommend_for_pattern("stable", cpu, mem, forecaster_bundle)
    comp = compare_to_static(rec, cpu, mem)

    assert "verdict" in comp
    assert "action" in comp
    assert "action_reason" in comp
    assert comp["action"] == ACTION_INCREASE
