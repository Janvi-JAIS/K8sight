import json
"""
Tests for K8sight Day 4 Baseline Comparison Harness (compare_right_sizing_baselines.py).
Verifies:
1. CPU normalization to millicores (cores, millicores, string with 'm').
2. Memory normalization to MiB (bytes, MiB, binary SI 'Mi'/'Gi', decimal SI 'M').
3. Percentage change calculations with valid, zero, and missing baselines.
4. Correct loading of Static Baseline, K8sight, KRR, and VPA evidence.
5. Missing recommendation handling without inventing values.
6. Unified comparison matrix assembly and coverage.
"""

from pathlib import Path
import os
import pytest
import numpy as np
import pandas as pd

from compare_right_sizing_baselines import (
    parse_cpu_to_millicores,
    parse_memory_to_mib,
    pct_change,
    load_static_baseline,
    load_k8sight_recommendations,
    load_krr_recommendation,
    load_vpa_recommendation,
    build_comparison_matrix,
)

import pathlib
_ROOT = pathlib.Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    not (_ROOT / "right_sizing_output" / "static_baseline.json").exists(),
    reason="Local run data is not in git; see README 'Data availability'.",
)

PROJECT_ROOT = Path(os.environ.get("K8SIGHT_DATA_DIR", str(Path(__file__).resolve().parent.parent.parent)))


# ----------------------------------------------------------------------
# 1. Parsing & Normalization Tests
# ----------------------------------------------------------------------
def test_parse_cpu_to_millicores():
    # Fractional cores -> millicores
    assert parse_cpu_to_millicores(0.01) == 10.0
    assert parse_cpu_to_millicores(0.2) == 200.0
    assert parse_cpu_to_millicores(0.5) == 500.0
    assert parse_cpu_to_millicores(1.0) == 1000.0

    # Millicores directly
    assert parse_cpu_to_millicores(25.0) == 25.0
    assert parse_cpu_to_millicores(580) == 580.0

    # String representations
    assert parse_cpu_to_millicores("25m") == 25.0
    assert parse_cpu_to_millicores("500m") == 500.0
    assert parse_cpu_to_millicores("0.5") == 500.0
    assert parse_cpu_to_millicores("1") == 1000.0

    # Missing and invalid inputs
    assert parse_cpu_to_millicores(None) is None
    assert parse_cpu_to_millicores("") is None
    assert parse_cpu_to_millicores("null") is None
    assert parse_cpu_to_millicores("not_provided") is None
    assert parse_cpu_to_millicores("invalid_cpu") is None


def test_parse_memory_to_mib():
    # Raw bytes -> MiB
    assert parse_memory_to_mib(104857600.0) == 100.0
    assert parse_memory_to_mib(67108864.0) == 64.0
    assert parse_memory_to_mib(134217728.0) == 128.0

    # Direct MiB numbers
    assert parse_memory_to_mib(64.0) == 64.0
    assert parse_memory_to_mib(250) == 250.0

    # Kubernetes strings
    assert parse_memory_to_mib("250Mi") == 250.0
    assert parse_memory_to_mib("1Gi") == 1024.0
    assert np.isclose(parse_memory_to_mib("64M"), 61.035, atol=0.01)

    # Missing and invalid inputs
    assert parse_memory_to_mib(None) is None
    assert parse_memory_to_mib("") is None
    assert parse_memory_to_mib("null") is None
    assert parse_memory_to_mib("not_provided") is None
    assert parse_memory_to_mib("invalid_mem") is None


def test_pct_change_calculations():
    # Valid non-zero baseline
    assert np.isclose(pct_change(580.0, 200.0), 190.0)
    assert np.isclose(pct_change(10.0, 200.0), -95.0)
    assert np.isclose(pct_change(25.0, 200.0), -87.5)
    assert np.isclose(pct_change(100.0, 64.0), 56.25)
    assert np.isclose(pct_change(250.0, 64.0), 290.625)

    # Zero or missing baseline -> None
    assert pct_change(580.0, 0.0) is None
    assert pct_change(580.0, None) is None
    assert pct_change(None, 200.0) is None
    assert pct_change(None, None) is None


# ----------------------------------------------------------------------
# 2. Loader & Source Preservation Tests
# ----------------------------------------------------------------------
def test_load_static_baseline():
    path = PROJECT_ROOT / "right_sizing_output" / "static_baseline.json"
    base = load_static_baseline(path)

    assert base["tool"] == "Static Baseline"
    assert base["cpu_request_mc"] == 200.0
    assert base["cpu_limit_mc"] == 500.0
    assert base["mem_request_mib"] == 64.0
    assert base["mem_limit_mib"] == 128.0
    assert base["has_cpu_limit"] is True
    assert base["has_mem_limit"] is True
    assert str(path) in base["source"]


def test_load_k8sight_recommendations():
    path = PROJECT_ROOT / "right_sizing_output" / "recommendations.json"
    recs = load_k8sight_recommendations(path)

    assert len(recs) == 5
    patterns = {r["pattern"] for r in recs}
    assert patterns == {"stable", "increasing", "periodic", "spike", "random_spike"}

    for r in recs:
        assert r["tool"] == "K8sight"
        assert r["cpu_request_mc"] == 580.0
        assert r["cpu_limit_mc"] == 760.0
        assert r["has_cpu_limit"] is True
        assert r["has_mem_limit"] is True
        assert r["mem_request_mib"] >= 16.0
        assert r["mem_limit_mib"] >= r["mem_request_mib"]


def test_load_krr_recommendation():
    path = PROJECT_ROOT / "reports" / "krr" / "krr-php-apache-summary.json"
    krr = load_krr_recommendation(path)

    assert krr["tool"] == "Robusta KRR"
    assert krr["cpu_request_mc"] == 10.0
    assert krr["cpu_limit_mc"] is None  # KRR deliberately omits CPU limits
    assert krr["has_cpu_limit"] is False
    assert krr["mem_request_mib"] == 100.0
    assert krr["mem_limit_mib"] == 100.0
    assert krr["has_mem_limit"] is True


def test_load_vpa_recommendation():
    path = PROJECT_ROOT / "reports" / "vpa" / "php-apache-vpa.json"
    vpa = load_vpa_recommendation(path)

    assert vpa["tool"] == "Kubernetes VPA"
    assert vpa["cpu_request_mc"] == 25.0
    assert vpa["cpu_limit_mc"] is None  # VPA recommender does not set limits
    assert vpa["has_cpu_limit"] is False
    assert vpa["mem_request_mib"] == 250.0
    assert vpa["mem_limit_mib"] is None  # VPA recommender target is request-only
    assert vpa["has_mem_limit"] is False


def test_missing_and_invalid_reports(tmp_path):
    # Non-existent files
    with pytest.raises(FileNotFoundError):
        load_static_baseline(tmp_path / "nonexistent.json")
    with pytest.raises(FileNotFoundError):
        load_k8sight_recommendations(tmp_path / "nonexistent.json")
    with pytest.raises(FileNotFoundError):
        load_krr_recommendation(tmp_path / "nonexistent.json")
    with pytest.raises(FileNotFoundError):
        load_vpa_recommendation(tmp_path / "nonexistent.json")

    # KRR report without target workload
    empty_krr = tmp_path / "empty_krr.json"
    empty_krr.write_text('{"scans": []}')
    with pytest.raises(ValueError, match="Workload 'php-apache' not found"):
        load_krr_recommendation(empty_krr)


# ----------------------------------------------------------------------
# 3. Comparison Matrix & Missing Data Handling
# ----------------------------------------------------------------------
def test_build_comparison_matrix_complete():
    static_base = {
        "cpu_request_mc": 200.0, "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0, "mem_limit_mib": 128.0,
        "source": "static_baseline.json",
    }
    k8sight_recs = [
        {"tool": "K8sight", "pattern": "stable", "cpu_request_mc": 580.0, "cpu_limit_mc": 760.0,
         "mem_request_mib": 35.0, "mem_limit_mib": 35.0, "has_cpu_limit": True, "has_mem_limit": True,
         "source": "recs.json", "action": "Increase"},
    ]
    krr_rec = {
        "tool": "Robusta KRR", "pattern": "aggregate", "cpu_request_mc": 10.0, "cpu_limit_mc": None,
        "mem_request_mib": 100.0, "mem_limit_mib": 100.0, "has_cpu_limit": False, "has_mem_limit": True,
        "source": "krr.json",
    }
    vpa_rec = {
        "tool": "Kubernetes VPA", "pattern": "aggregate", "cpu_request_mc": 25.0, "cpu_limit_mc": None,
        "mem_request_mib": 250.0, "mem_limit_mib": None, "has_cpu_limit": False, "has_mem_limit": False,
        "source": "vpa.json",
    }

    df = build_comparison_matrix(static_base, k8sight_recs, krr_rec, vpa_rec)

    assert len(df) == 4
    tools = list(df["tool"])
    assert tools == ["Static Baseline", "K8sight", "Robusta KRR", "Kubernetes VPA"]

    # Check percentage calculations
    k8_row = df[df["tool"] == "K8sight"].iloc[0]
    assert np.isclose(k8_row["cpu_request_vs_static_pct"], 190.0)
    assert np.isclose(k8_row["cpu_limit_vs_static_pct"], 52.0)
    assert np.isclose(k8_row["mem_request_vs_static_pct"], -45.3125)

    krr_row = df[df["tool"] == "Robusta KRR"].iloc[0]
    assert np.isclose(krr_row["cpu_request_vs_static_pct"], -95.0)
    assert pd.isna(krr_row["cpu_limit_vs_static_pct"])  # Missing limit doesn't compute percent
    assert not krr_row["cpu_limit_provided"]

    vpa_row = df[df["tool"] == "Kubernetes VPA"].iloc[0]
    assert np.isclose(vpa_row["cpu_request_vs_static_pct"], -87.5)
    assert np.isclose(vpa_row["mem_request_vs_static_pct"], 290.625)
    assert pd.isna(vpa_row["cpu_limit_vs_static_pct"])
    assert pd.isna(vpa_row["mem_limit_vs_static_pct"])
    assert not vpa_row["cpu_limit_provided"]
    assert not vpa_row["mem_limit_provided"]


# ----------------------------------------------------------------------
# 4. Robusta KRR Offline Strategy & Validation Tests
# ----------------------------------------------------------------------
from compare_right_sizing_baselines import evaluate_offline_krr_strategy, generate_comparison_report


def test_evaluate_offline_krr_strategy_real_traces():
    recs = evaluate_offline_krr_strategy(PROJECT_ROOT)
    assert len(recs) == 5

    patterns = {r["workload_pattern"] for r in recs}
    assert patterns == {"stable", "increasing", "periodic", "spike", "random_spike"}

    for r in recs:
        assert r["tool"] == "Robusta KRR (Offline Strategy)"
        assert r["split"] == "test"
        assert r["strategy"] == "simple"
        assert r["is_exact_strategy_reproduction"] is False  # Disclosed differences in sampling/window
        assert r["evaluation_label"] == "KRR-inspired empirical estimate"
        assert r["n_active_samples"] >= 20
        assert r["duration_seconds"] >= 280.0

        # CPU proposal semantics
        assert 490.0 <= r["cpu_request_mc"] <= 505.0
        assert r["cpu_limit_mc"] is None
        assert r["has_cpu_limit"] is False

        # Memory proposal semantics (configured floor is 100Mi)
        assert r["mem_request_mib"] == 100.0
        assert r["mem_limit_mib"] == 100.0
        assert r["has_mem_limit"] is True

        # Unclamped empirical proposal preserved in separate field
        assert 20.0 <= r["unclamped_mem_request_mib"] <= 50.0
        assert r["unclamped_mem_limit_mib"] == r["unclamped_mem_request_mib"]

        # Discrepancies and caveats recorded
        assert len(r["discrepancies_from_live_krr"]) >= 4
        assert Path(r["source"]).is_file()


def test_krr_memory_floor_application_and_limit_semantics():
    """Validates KRR runner memory floor clamping and limit=request semantics."""
    recs = evaluate_offline_krr_strategy(PROJECT_ROOT, memory_min_value_mib=100.0)
    for r in recs:
        # 1. Configured floor must be applied
        assert r["mem_request_mib"] == 100.0
        # 2. Limit must equal request
        assert r["mem_limit_mib"] == r["mem_request_mib"]
        # 3. Unclamped empirical sizing is strictly less than floor for benchmark workloads
        assert r["unclamped_mem_request_mib"] < 50.0
        assert r["unclamped_mem_limit_mib"] == r["unclamped_mem_request_mib"]


def test_krr_custom_floor_behavior():
    """Validates custom memory floor (e.g. 10Mi) preserves unclamped values when above floor."""
    recs = evaluate_offline_krr_strategy(PROJECT_ROOT, memory_min_value_mib=10.0)
    for r in recs:
        # When floor is 10Mi, empirical values (22-47Mi) are above floor and remain unclamped
        assert r["mem_request_mib"] == r["unclamped_mem_request_mib"]
        assert r["mem_limit_mib"] == r["mem_request_mib"]


def test_evaluate_offline_krr_strategy_validation_failures(tmp_path):
    # 1. Missing split mapping
    with pytest.raises(FileNotFoundError, match="Split mapping not found"):
        evaluate_offline_krr_strategy(tmp_path)

    # Setup mock project directory
    schema_dir = tmp_path / "dataset_schema_v1"
    split_dir = schema_dir / "training_datasets" / "k8sight_cpu_memory_v1"
    split_dir.mkdir(parents=True)
    split_file = split_dir / "split_mapping.json"

    split_data = {
        "test_runs": {
            "run_ids": ["mock_run_stable"]
        }
    }
    split_file.write_text(json.dumps(split_data), encoding="utf-8")

    # Setup mock acceptance record
    acc_dir = schema_dir / "acceptance_records"
    acc_dir.mkdir(parents=True)

    run_dir = schema_dir / "validated_runs_day5" / "mock_run_stable"
    run_dir.mkdir(parents=True)
    obs_file = run_dir / "observations.csv"

    acc_record = {
        "run_id": "mock_run_stable",
        "workload_pattern": "stable",
        "pattern": "stable",
        "designated_output_path": "dataset_schema_v1/validated_runs_day5/mock_run_stable"
    }
    (acc_dir / "mock_run_stable-record.json").write_text(json.dumps(acc_record), encoding="utf-8")

    # 2. Inadequate samples (< 8)
    obs_file.write_text(
        "timestamp_utc,sample_phase,cpu_usage_cores,memory_working_set_bytes\n"
        "2026-10-18T00:00:00Z,active,0.5,20000000\n"
        "2026-10-18T00:00:15Z,active,0.5,20000000\n"
        "2026-10-18T00:00:30Z,active,0.5,20000000\n"
    )
    with pytest.raises(ValueError, match="(?i)insufficient active samples"):
        evaluate_offline_krr_strategy(tmp_path)

    # 3. Inverted timestamps (>= 8 samples but end <= start)
    inverted_lines = [
        "timestamp_utc,sample_phase,cpu_usage_cores,memory_working_set_bytes",
        "2026-10-18T00:05:00Z,active,0.5,20000000",
        "2026-10-18T00:04:45Z,active,0.5,20000000",
        "2026-10-18T00:04:30Z,active,0.5,20000000",
        "2026-10-18T00:04:15Z,active,0.5,20000000",
        "2026-10-18T00:04:00Z,active,0.5,20000000",
        "2026-10-18T00:03:45Z,active,0.5,20000000",
        "2026-10-18T00:03:30Z,active,0.5,20000000",
        "2026-10-18T00:01:00Z,active,0.5,20000000",
    ]
    obs_file.write_text("\n".join(inverted_lines) + "\n")
    with pytest.raises(ValueError, match="(?i)inconsistent timestamps"):
        evaluate_offline_krr_strategy(tmp_path)


def test_build_comparison_matrix_with_offline_krr():
    static_base = {
        "cpu_request_mc": 200.0, "cpu_limit_mc": 500.0,
        "mem_request_mib": 64.0, "mem_limit_mib": 128.0,
        "source": "static_baseline.json",
    }
    k8sight_recs = [
        {"tool": "K8sight", "pattern": "stable", "cpu_request_mc": 680.0, "cpu_limit_mc": 890.0,
         "mem_request_mib": 25.0, "mem_limit_mib": 25.0, "has_cpu_limit": True, "has_mem_limit": True,
         "source": "recs.json", "action": "Increase"},
    ]
    krr_offline_recs = [
        {"tool": "Robusta KRR (Offline Strategy)", "pattern": "stable", "workload_pattern": "stable",
         "run_id": "stable-run-01", "cpu_request_mc": 495.0, "cpu_limit_mc": None, "has_cpu_limit": False,
         "mem_request_mib": 22.0, "mem_limit_mib": 22.0, "has_mem_limit": True,
         "source": "obs.csv", "provenance_note": "P95 CPU 495m, peak mem 22MiB"},
    ]
    krr_rec = {
        "tool": "Robusta KRR", "pattern": "aggregate", "cpu_request_mc": 10.0, "cpu_limit_mc": None,
        "mem_request_mib": 100.0, "mem_limit_mib": 100.0, "has_cpu_limit": False, "has_mem_limit": True,
        "source": "krr.json",
    }
    vpa_rec = {
        "tool": "Kubernetes VPA", "pattern": "aggregate", "cpu_request_mc": 25.0, "cpu_limit_mc": None,
        "mem_request_mib": 250.0, "mem_limit_mib": None, "has_cpu_limit": False, "has_mem_limit": False,
        "source": "vpa.json",
    }

    # Build offline rec with both clamped and unclamped memory
    krr_offline_recs[0]["unclamped_mem_request_mib"] = 22.0
    krr_offline_recs[0]["unclamped_mem_limit_mib"] = 22.0
    krr_offline_recs[0]["mem_request_mib"] = 100.0
    krr_offline_recs[0]["mem_limit_mib"] = 100.0

    df = build_comparison_matrix(static_base, k8sight_recs, krr_rec, vpa_rec, krr_offline_recs=krr_offline_recs)

    # 6 rows: static, k8sight, krr configured, krr empirical, krr historical, vpa historical
    assert len(df) == 6
    assert set(df["evaluation_mode"]) == {
        "deployed_configuration",
        "forecast_informed_active",
        "krr_configured_strategy_offline_estimate",
        "krr_inspired_empirical_estimate",
        "historical_cold_start_fallback",
        "historical_idle_decay_floor",
    }

    # Verify memory floor enforcement in configured strategy row
    cfg_row = df[df["evaluation_mode"] == "krr_configured_strategy_offline_estimate"].iloc[0]
    assert cfg_row["mem_request_mib"] == 100.0
    assert cfg_row["mem_limit_mib"] == 100.0
    assert cfg_row["unclamped_mem_request_mib"] == 22.0

    # Verify empirical row retains unclamped sizing
    emp_row = df[df["evaluation_mode"] == "krr_inspired_empirical_estimate"].iloc[0]
    assert emp_row["mem_request_mib"] == 22.0
    assert emp_row["mem_limit_mib"] == 22.0

    # Verify absence of Goldilocks anywhere in matrix
    assert "goldilocks" not in df.to_string().lower()

    # Generate report and verify contents
    report = generate_comparison_report(df, static_base, k8sight_recs, krr_rec, vpa_rec, krr_offline_recs)
    assert "advisory resource-sizing comparison" in report
    assert "goldilocks" not in report.lower()
    assert "krr_configured_strategy_offline_estimate" in report
    assert "krr_inspired_empirical_estimate" in report
