"""Regression tests for train_workload_classifier.py in both legacy and feature-window dataset modes."""

import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import pytest

from train_workload_classifier import (
    CLASS_ORDER,
    FEATURE_NAMES,
    extract_window_features,
    load_and_validate_feature_windows,
    evaluate_split,
    train_from_feature_windows,
    make_model,
    smoothness_table,
    parse_timestamps,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REAL_DATASET_CSV = (
    PROJECT_ROOT
    / "dataset_schema_v1"
    / "training_datasets"
    / "k8sight_cpu_memory_v1"
    / "feature_windows.csv"
)


def test_feature_names_and_extractor_exported():
    assert len(FEATURE_NAMES) == 16
    assert "cpu_cv" in FEATURE_NAMES
    assert "mem_cpu_corr" in FEATURE_NAMES

    # Test extract_window_features runs correctly on synthetic inputs
    cpu_mc = [100.0, 105.0, 110.0, 115.0, 120.0, 125.0, 130.0, 135.0]
    mem_mib = [50.0, 50.1, 50.2, 50.3, 50.4, 50.5, 50.6, 50.7]
    feats = extract_window_features(cpu_mc, mem_mib)
    assert set(feats.keys()) == set(FEATURE_NAMES)
    assert all(np.isfinite(v) for v in feats.values())


def test_load_and_validate_feature_windows_on_official_dataset():
    assert REAL_DATASET_CSV.is_file(), f"Missing dataset: {REAL_DATASET_CSV}"
    train_df, test_df = load_and_validate_feature_windows(REAL_DATASET_CSV)

    assert len(train_df) == 94
    assert len(test_df) == 48

    train_runs = set(train_df["run_id"].unique())
    test_runs = set(test_df["run_id"].unique())

    assert len(train_runs) == 10
    assert len(test_runs) == 5
    assert train_runs.intersection(test_runs) == set()

    assert set(train_df["pattern"].unique()) == set(CLASS_ORDER)
    assert set(test_df["pattern"].unique()) == set(CLASS_ORDER)

    for f in FEATURE_NAMES:
        assert f in train_df.columns
        assert f in test_df.columns
        assert np.isfinite(train_df[f].to_numpy()).all()
        assert np.isfinite(test_df[f].to_numpy()).all()


def test_load_and_validate_feature_windows_rejects_malformed(tmp_path):
    df = pd.read_csv(REAL_DATASET_CSV)

    # 1. Missing split column
    bad_df = df.drop(columns=["split"])
    p1 = tmp_path / "no_split.csv"
    bad_df.to_csv(p1, index=False)
    with pytest.raises(SystemExit):
        load_and_validate_feature_windows(p1)

    # 2. Non-finite values
    bad_df = df.copy()
    bad_df.loc[0, "cpu_cv"] = np.nan
    p2 = tmp_path / "nan_feature.csv"
    bad_df.to_csv(p2, index=False)
    with pytest.raises(SystemExit):
        load_and_validate_feature_windows(p2)

    # 3. Run overlap between train and test
    bad_df = df.copy()
    overlapping_run = bad_df[bad_df["split"] == "test"]["run_id"].iloc[0]
    bad_df.loc[bad_df["run_id"] == overlapping_run, "split"] = "train"
    first_idx = bad_df.index[bad_df["run_id"] == overlapping_run][0]
    bad_df.loc[first_idx, "split"] = "test"
    p3 = tmp_path / "overlap.csv"
    bad_df.to_csv(p3, index=False)
    with pytest.raises(SystemExit):
        load_and_validate_feature_windows(p3)

    # 4. Missing a workload class in test split
    bad_df = df.copy()
    bad_df = bad_df[~((bad_df["split"] == "test") & (bad_df["pattern"] == "stable"))]
    p4 = tmp_path / "missing_class.csv"
    bad_df.to_csv(p4, index=False)
    with pytest.raises(SystemExit):
        load_and_validate_feature_windows(p4)


def test_evaluate_split_runs_and_excludes_leakage():
    train_df, test_df = load_and_validate_feature_windows(REAL_DATASET_CSV)

    res_lr = evaluate_split(train_df, test_df, "logistic_regression")
    assert "accuracy" in res_lr
    assert "balanced_accuracy" in res_lr
    assert "macro_f1" in res_lr
    assert res_lr["n_train"] == 94
    assert res_lr["n_test"] == 48

    res_rf = evaluate_split(train_df, test_df, "random_forest")
    assert "macro_f1" in res_rf
    assert res_rf["n_train"] == 94
    assert res_rf["n_test"] == 48

    res_dummy = evaluate_split(train_df, test_df, "dummy_stratified")
    assert "macro_f1" in res_dummy


def test_train_from_feature_windows_pipeline_dry_run(tmp_path):
    out_dir = tmp_path / "classifier_output_test"
    code = train_from_feature_windows(
        REAL_DATASET_CSV,
        out_dir,
        n_shuffle_repeats=2,
    )
    assert code == 0

    expected_files = [
        "workload_classifier.joblib",
        "workload_features.py",
        "feature_class_means.csv",
        "feature_weights.csv",
        "feature_config.json",
        "classification_report.txt",
        "confusion_matrix.csv",
        "metrics.json",
        "run_manifest.json",
        "README.md",
    ]
    for name in expected_files:
        p = out_dir / name
        assert p.is_file(), f"Expected artifact not created: {name}"
        assert p.stat().st_size > 0

    # Verify bundle structure
    bundle = joblib.load(out_dir / "workload_classifier.joblib")
    assert "model" in bundle
    assert "config" in bundle
    config = bundle["config"]
    assert config["feature_names"] == FEATURE_NAMES
    assert "pattern" not in config["feature_names"]
    assert "run_id" not in config["feature_names"]
    assert "split" not in config["feature_names"]
    assert config["trained_on"] == "train_partition_only"

    # Verify metrics limitations documented
    metrics = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
    assert len(metrics["limitations"]) >= 4
    assert any("Test set contains exactly one run per workload class" in lim for lim in metrics["limitations"])
    assert any("stable class has only two accepted runs" in lim for lim in metrics["limitations"])
    assert any("CFS throttling evidence is unknown" in lim for lim in metrics["limitations"])


def test_legacy_helpers_remain_functional():
    model_lr = make_model("logistic_regression")
    assert model_lr is not None
    model_rf = make_model("random_forest")
    assert model_rf is not None
    model_dummy = make_model("dummy_stratified")
    assert model_dummy is not None

    ts = parse_timestamps(pd.Series(["2026-10-14T01:00:00Z"]))
    assert len(ts) == 1
    assert isinstance(ts.iloc[0], float)
