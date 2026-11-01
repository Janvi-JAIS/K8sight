"""
Tests connecting workload classification to CPU forecasting in K8sight.
Verifies that traces of CPU millicores and memory MiB are correctly classified
by the trained classifier and routed to the appropriate CPU forecasting model.
"""

from pathlib import Path
import numpy as np
import pytest

from forecast_workload import (
    load_classifier_bundle,
    load_forecaster_bundle,
    classify_and_forecast_workload,
    CLASS_ORDER,
)


@pytest.fixture(scope="module")
def classifier_bundle():
    return load_classifier_bundle()


@pytest.fixture(scope="module")
def forecaster_bundle():
    return load_forecaster_bundle()


def test_load_bundles(classifier_bundle, forecaster_bundle):
    """Verify that both classifier and forecaster bundles load with expected keys."""
    assert "model" in classifier_bundle
    assert "config" in classifier_bundle
    assert set(forecaster_bundle.keys()) == set(CLASS_ORDER)
    for p in CLASS_ORDER:
        entry = forecaster_bundle[p]
        assert "model" in entry
        assert "model_type" in entry
        assert entry["horizon"] == 4


def test_insufficient_samples(classifier_bundle, forecaster_bundle):
    """Verify that input shorter than 8 samples raises ValueError."""
    cpu_short = [100.0] * 7
    mem_short = [50.0] * 7
    with pytest.raises(ValueError, match="Need at least 8 samples"):
        classify_and_forecast_workload(
            cpu_short, mem_short,
            classifier_bundle=classifier_bundle,
            forecaster_bundle=forecaster_bundle,
        )


def test_classify_and_forecast_stable_pattern(classifier_bundle, forecaster_bundle):
    """Verify classification and forecasting on a constant/stable CPU signal."""
    n = 12
    cpu = np.full(n, 150.0)
    mem = np.full(n, 32.0)

    res = classify_and_forecast_workload(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
        horizon=4,
        refit_to_recent=True,
    )

    assert res["predicted_pattern"] == "stable"
    assert res["majority_share"] > 0.5
    assert len(res["window_predictions"]) == n - 8 + 1
    assert len(res["forecast"]) == 4
    assert np.all(res["forecast"] >= 0)
    assert np.all(np.isfinite(res["forecast"]))
    assert np.isclose(res["forecast_mean_mc"], 150.0)
    assert np.isclose(res["forecast_max_mc"], 150.0)


def test_classify_and_forecast_periodic_pattern(classifier_bundle, forecaster_bundle):
    """Verify classification and forecasting on a periodic sinusoidal signal."""
    n = 16
    t = np.arange(n)
    cpu = 200.0 + 80.0 * np.sin(2 * np.pi * t / 8)
    mem = 60.0 + 5.0 * np.cos(2 * np.pi * t / 8)

    res = classify_and_forecast_workload(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
        horizon=4,
        refit_to_recent=True,
    )

    assert res["predicted_pattern"] == "periodic"
    assert res["majority_share"] > 0.5
    assert len(res["forecast"]) == 4
    assert np.all(res["forecast"] >= 0)
    assert np.all(np.isfinite(res["forecast"]))
    assert res["step_seconds"] == 15


def test_classify_and_forecast_refit_false(classifier_bundle, forecaster_bundle):
    """Verify prediction using pre-fitted bundle model without recent re-fitting."""
    n = 10
    cpu = np.full(n, 120.0)
    mem = np.full(n, 25.0)

    res = classify_and_forecast_workload(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
        horizon=4,
        refit_to_recent=False,
    )

    assert res["predicted_pattern"] in CLASS_ORDER
    assert len(res["forecast"]) == 4
    assert np.all(np.isfinite(res["forecast"]))


def test_custom_horizon(classifier_bundle, forecaster_bundle):
    """Verify arbitrary forecast horizon (e.g. 8 steps = 120s)."""
    n = 10
    cpu = np.linspace(100.0, 200.0, n)
    mem = np.full(n, 40.0)

    res = classify_and_forecast_workload(
        cpu, mem,
        classifier_bundle=classifier_bundle,
        forecaster_bundle=forecaster_bundle,
        horizon=8,
        refit_to_recent=True,
    )

    assert len(res["forecast"]) == 8
    assert res["horizon_steps"] == 8
    assert np.all(res["forecast"] >= 0)

def test_mismatched_trace_lengths(classifier_bundle, forecaster_bundle):
    """Verify that mismatched CPU and memory lengths raise ValueError."""
    cpu = [100.0] * 12
    mem = [50.0] * 9
    with pytest.raises(ValueError, match="CPU and memory traces must have equal length"):
        classify_and_forecast_workload(
            cpu, mem,
            classifier_bundle=classifier_bundle,
            forecaster_bundle=forecaster_bundle,
        )
