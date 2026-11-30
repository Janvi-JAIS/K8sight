#!/usr/bin/env python3
"""
K8sight - forecast_workload.py

Proof-of-concept CPU forecaster, one model per workload pattern, built from
the corrected, ML-ready dataset or the accepted multi-run dataset (dataset_schema_v1).
No Docker / Kubernetes / Prometheus needed.

Run:  python forecast_workload.py --dataset dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1
      (optional) --project-dir /path/to/k8sight-locust
      (optional) --output-dir forecast_output_v1

Design, in one paragraph
  Each pattern (stable/increasing/periodic/spike/random_spike) is evaluated
  using walk-forward backtesting: train on samples up to time t, predict
  t+1..t+HORIZON, slide forward one step, repeat. In the multi-run evaluation,
  candidate models are compared on the training partition (10 runs) to select
  the best model per pattern, and evaluated on the held-out test partition (5 runs,
  one per pattern) with zero run overlap. Horizon = 4 steps = 60 seconds (at 15s cadence).
  Longer horizons (15-20 minutes) are not evaluated because individual runs are under 10 minutes.
"""

import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform
import sys
import warnings

import numpy as np

try:
    import pandas as pd
    import statsmodels
    import joblib
except ImportError as e:
    sys.exit(f"Missing dependency ({e}). Run: pip install pandas statsmodels matplotlib joblib")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAVE_MPL = True
except ImportError:
    HAVE_MPL = False

warnings.filterwarnings("ignore")  # statsmodels convergence chatter on tiny windows

# ----------------------------------------------------------------------
# CONFIG
# ----------------------------------------------------------------------
CLASS_ORDER = ["stable", "increasing", "periodic", "spike", "random_spike"]
SCHEMA = ["timestamp", "pod", "cpu_cores", "cpu_millicores",
          "memory_bytes", "memory_mib", "pattern"]
STEP_SECONDS = 15
STEP_TOLERANCE = 1.5
HORIZON = 4                 # 4 * 15s = 60s ahead
MIN_TRAIN = 12              # need this many points before the first backtest origin
TIE_MARGIN = 0.05           # if two models' MAE differ by < 5%, keep the simpler one
SIMPLICITY_ORDER = ["naive", "drift", "holt", "seasonal_naive", "arima", "holt_winters"]
SEED = 42


# ----------------------------------------------------------------------
# forecasting models - imported from the shared module so joblib can
# unpickle them later from a different script (e.g. right_sizing_engine.py)
# ----------------------------------------------------------------------
from forecasting_models import (NaiveModel, DriftModel, SeasonalNaiveModel, HoltModel,
                                HoltWintersModel, ArimaModel, model_registry_for, SEASONAL_PERIOD)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def fail(msg):
    print(f"\n[FAIL] {msg}")
    sys.exit(1)


def stage(msg):
    print(f"\n=== {msg}")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.integer, int)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return o


def parse_timestamps(series):
    num = pd.to_numeric(series, errors="coerce")
    if num.notna().all():
        return num.astype(float)
    dt = pd.to_datetime(series, utc=True, errors="coerce")
    if dt.isna().any():
        fail("Could not parse some timestamps.")
    return (dt - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()


def load_and_validate(input_csv):
    if not input_csv.exists():
        fail(f"Input not found: {input_csv}")
    df = pd.read_csv(input_csv)
    if list(df.columns) != SCHEMA:
        fail(f"columns {list(df.columns)} != {SCHEMA}")
    problems = []
    if df.isna().any().any():
        problems.append("missing values present")
    if set(df["pattern"].unique()) != set(CLASS_ORDER):
        problems.append(f"labels {sorted(df['pattern'].unique())} != {sorted(CLASS_ORDER)}")
    if (df["cpu_millicores"] < 0).any():
        problems.append("negative CPU values")
    df["ts"] = parse_timestamps(df["timestamp"])
    if df.duplicated(["ts", "pod", "pattern"]).any():
        problems.append("duplicate (timestamp, pod, pattern) rows")
    if problems:
        fail("Data validation failed: " + "; ".join(problems))
    return df


def build_segments(df):
    """
    For each pattern: sort by time, then split into continuous, gap-free
    segments wherever the gap between consecutive timestamps deviates from
    STEP_SECONDS by more than STEP_TOLERANCE. Segments are returned in
    chronological order. A gap is never bridged - each segment is a series
    with a genuine, uniform 15s spacing throughout.
    """
    segments, notes = {}, []
    for pattern, g in df.groupby("pattern"):
        g = g.sort_values("ts").reset_index(drop=True)
        pods = g["pod"].unique()
        if len(pods) != 1:
            fail(f"{pattern}: expected one pod, found {list(pods)}")
        ts = g["ts"].to_numpy()
        cpu = g["cpu_millicores"].to_numpy(dtype=float)
        dts = np.diff(ts)
        break_after = np.where(np.abs(dts - STEP_SECONDS) > STEP_TOLERANCE)[0]
        bounds = [0] + [b + 1 for b in break_after] + [len(g)]
        segs = []
        for s, e in zip(bounds[:-1], bounds[1:]):
            segs.append({"y": cpu[s:e], "ts_start": float(ts[s]), "ts_end": float(ts[e - 1]),
                        "n": e - s})
        if break_after.size:
            gap_desc = ", ".join(f"{dts[b]:.0f}s" for b in break_after)
            notes.append(f"{pattern}: {break_after.size} timestamp gap(s) ({gap_desc}); "
                        f"split into {len(segs)} continuous segment(s), no window trained or "
                        f"forecast across a gap")
        segments[pattern] = segs
    return segments, notes


# ----------------------------------------------------------------------
# backtest
# ----------------------------------------------------------------------
def walk_forward_backtest(pattern, segs):
    """Runs the walk-forward backtest independently within each continuous
    segment (never across a gap), then pools the results for the pattern."""
    registry = model_registry_for(pattern)
    rows = []
    n_origins = 0
    usable_segs, skipped_segs = 0, []
    for si, seg in enumerate(segs):
        y = seg["y"]
        n = len(y)
        max_origin = n - HORIZON - 1
        if max_origin < MIN_TRAIN - 1:
            skipped_segs.append({"segment": si, "n_points": n})
            continue
        usable_segs += 1
        for origin in range(MIN_TRAIN - 1, max_origin + 1):
            train = y[:origin + 1]
            actual = y[origin + 1: origin + 1 + HORIZON]
            for mname, mcls in registry.items():
                model = mcls().fit(train)
                pred = np.asarray(model.predict(HORIZON), dtype=float)
                for h in range(HORIZON):
                    rows.append({"pattern": pattern, "segment": si, "origin": origin,
                                "horizon_step": h + 1, "model": mname,
                                "actual": float(actual[h]), "predicted": float(pred[h]),
                                "abs_error": float(abs(actual[h] - pred[h])),
                                "sq_error": float((actual[h] - pred[h]) ** 2)})
            n_origins += 1
    if n_origins == 0:
        fail(f"{pattern}: no segment has {MIN_TRAIN + HORIZON}+ points; cannot backtest. "
             f"Segment sizes: {[s['n'] for s in segs]}")
    return pd.DataFrame(rows), n_origins, usable_segs, skipped_segs


def select_model(bt_pattern):
    agg = bt_pattern.groupby("model").agg(mae=("abs_error", "mean"),
                                          rmse=("sq_error", lambda s: float(np.sqrt(s.mean())))).reset_index()
    best_mae = agg["mae"].min()
    within_margin = agg[agg["mae"] <= best_mae * (1 + TIE_MARGIN)]["model"].tolist()
    order = {m: i for i, m in enumerate(SIMPLICITY_ORDER)}
    selected = sorted(within_margin, key=lambda m: order.get(m, 99))[0]
    return selected, agg.set_index("model").to_dict("index")


# ----------------------------------------------------------------------
# README (Legacy Single-CSV Run)
# ----------------------------------------------------------------------
def write_readme(path, ctx):
    L = []
    a = L.append
    a("# K8sight - CPU forecaster (proof of concept)")
    a("")
    a("Produced by `forecast_workload.py`. One forecasting model per workload pattern, "
      f"predicting `cpu_millicores` {HORIZON} steps ({HORIZON * STEP_SECONDS}s) ahead. "
      "**Scope note:** the original K8sight target was a 15-20 minute forecast horizon; the longest "
      "collected run is under 10 minutes, so a 15-20 minute horizon would extrapolate past all available "
      "data. This stage forecasts 60 seconds ahead instead, and the gap should be listed as an open item, "
      "to be closed by collecting longer continuous runs.")
    a("")
    a("## Data")
    a(f"- Input: `{ctx['input_name']}` (SHA-256 `{ctx['input_sha'][:16]}...`).")
    a("- Target: `cpu_millicores`. Memory is not forecast in this stage.")
    a("- One continuous series per pattern (one pod, one Locust run each), split into gap-free segments "
      "where needed (see Gap handling below). Series are never mixed across patterns: forecasting is "
      "per-pattern, matching the assumption that the pattern is already known (from the classifier, or "
      "from which experiment is being run) at forecast time.")
    a("")
    a("## Gap handling")
    a("Some Prometheus collections have missing samples (observations legitimately unavailable, not just "
      "flat zeroes). Rather than interpolating across gaps or pretending time is continuous, the "
      "series is split at any interval differing from 15s by more than 1.5s.")
    a(f"- Walk-forward backtests run only inside continuous segments of >= {MIN_TRAIN + HORIZON} points.")
    a("- The final model is fit on the latest continuous segment (freshest available regime).")
    if ctx["seg_notes"]:
        for n in ctx["seg_notes"]:
            a(f"  - {n}")
    a("")
    a("## Candidate models")
    a("Simple, standard time-series baselines:")
    a("- `naive`: last observed value repeated for all steps (persistence). The baseline to beat.")
    a("- `drift`: linear trend fit on the window, extrapolated forward.")
    a("- `holt`: Holt's linear exponential smoothing (additive trend, no seasonality).")
    a("- `seasonal_naive` (Periodic only): repeats the value from one full cycle (8 samples = 120s) ago.")
    a("- `arima`: automated selection across ARIMA(p,1,q) for p,q in {0,1}. "
      "Falls back to naive if estimation fails.")
    a("- `holt_winters` (Periodic only): additive trend + additive seasonal (period=8 samples). "
      "Falls back to seasonal_naive if estimation fails.")
    a("")
    a(f"Selection rule: model with lowest backtest MAE. If two candidates are within {TIE_MARGIN * 100:.0f}% "
      "of each other, the simpler model is preferred (simplicity order: "
      f"{' > '.join(SIMPLICITY_ORDER)}).")
    a("")
    a("## Results")
    a("")
    a("| Pattern | Selected model | Backtest MAE (mc) | Backtest RMSE (mc) | Naive MAE (mc) | Status vs naive |")
    a("|---|---|---:|---:|---:|---|")
    for p in CLASS_ORDER:
        r = ctx["per_pattern"][p]
        sel = r["selected"]
        mae = r["mae"]
        rmse = r["rmse"]
        nmae = r["naive_mae"]
        status = "baseline" if sel == "naive" else (f"-{(nmae - mae) / nmae * 100:.1f}% error" if mae < nmae else "selected by rule")
        a(f"| {p} | {sel} | {mae:.2f} | {rmse:.2f} | {nmae:.2f} | {status} |")
    a("")
    a("### All candidate backtest MAE per pattern (millicores)")
    a("")
    header = ["Pattern"] + [m for m in SIMPLICITY_ORDER if any(m in ctx["per_pattern"][p]["all_models"] for p in CLASS_ORDER)]
    a("| " + " | ".join(header) + " |")
    a("|" + "|".join("---:" if i else "---" for i in range(len(header))) + "|")
    for p in CLASS_ORDER:
        row = [p]
        for m in header[1:]:
            val = ctx["per_pattern"][p]["all_models"].get(m, {}).get("mae", None)
            row.append(f"{val:.2f}" if val is not None else "-")
        a("| " + " | ".join(row) + " |")
    a("")
    a("## Files")
    for name, desc in ctx["file_descriptions"].items():
        a(f"- `{name}`: {desc}")
    a("")
    a("## How to load the saved models")
    a("```python")
    a("import joblib")
    a("bundle = joblib.load('forecasters.joblib')")
    a("# e.g. predict next 4 steps for periodic load:")
    a("forecast = bundle['periodic']['model'].predict(4)  # returns array of 4 CPU millicore values")
    a("```")
    a("")
    a("## Reproducibility")
    a(f"Seed: {SEED}. Python {platform.python_version()}, pandas {pd.__version__}, "
      f"numpy {np.__version__}, statsmodels {statsmodels.__version__}, joblib {joblib.__version__}.")
    Path(path).write_text("\n".join(L) + "\n")


# ----------------------------------------------------------------------
# Workload Classification & Forecasting Integration Interface
# ----------------------------------------------------------------------
def load_forecaster_bundle(path=None):
    """Loads the saved per-pattern forecaster bundle."""
    if path is None:
        v1_path = Path(__file__).resolve().parent / "forecast_output_v1" / "forecasters.joblib"
        path = v1_path if v1_path.is_file() else Path(__file__).resolve().parent / "forecast_output" / "forecasters.joblib"
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Forecaster bundle not found: {path}")
    return joblib.load(path)


def load_classifier_bundle(path=None):
    """Loads the saved workload classifier bundle."""
    if path is None:
        path = Path(__file__).resolve().parent / "classifier_output_v1" / "workload_classifier.joblib"
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Classifier bundle not found: {path}")
    return joblib.load(path)


def classify_and_forecast_workload(
    cpu_millicores,
    memory_mib,
    classifier_bundle=None,
    forecaster_bundle=None,
    horizon=HORIZON,
    refit_to_recent=True,
):
    """
    Connects workload classification to CPU forecasting.

    1. Classifies the incoming CPU/memory trace into a workload pattern using the trained classifier.
    2. Selects the corresponding forecasting model for the predicted pattern.
    3. Forecasts the next `horizon` CPU values.

    Parameters
    ----------
    cpu_millicores : array-like
        1D sequence of observed CPU millicores (at least 8 samples).
    memory_mib : array-like
        1D sequence of observed memory MiB (at least 8 samples).
    classifier_bundle : dict, optional
        Preloaded workload classifier bundle. If None, loaded automatically.
    forecaster_bundle : dict, optional
        Preloaded forecasters bundle. If None, loaded automatically.
    horizon : int, default 4
        Number of steps ahead to forecast (default 4 = 60s at 15s interval).
    refit_to_recent : bool, default True
        If True, fits the selected pattern's model family on the incoming CPU
        series so the forecast extends from current observed levels. If False,
        uses the saved model's parameters directly.

    Returns
    -------
    dict
        - "predicted_pattern": majority workload class (e.g. "periodic")
        - "majority_share": confidence fraction of window predictions
        - "window_predictions": list of window-level classifications
        - "model_type": selected forecasting model type (e.g. "naive", "arima")
        - "forecast": 1D numpy array of length `horizon` (clipped non-negative)
        - "forecast_mean_mc": mean of forecasted CPU millicores
        - "forecast_max_mc": max of forecasted CPU millicores
        - "horizon_steps": number of steps forecast
        - "step_seconds": 15
    """
    from train_workload_classifier import classify_trace

    if classifier_bundle is None:
        classifier_bundle = load_classifier_bundle()
    if forecaster_bundle is None:
        forecaster_bundle = load_forecaster_bundle()

    cpu = np.asarray(cpu_millicores, dtype=float)
    mem = np.asarray(memory_mib, dtype=float)

    if len(cpu) < 8 or len(mem) < 8:
        raise ValueError(f"Need at least 8 samples (received cpu={len(cpu)}, mem={len(mem)})")

    if len(cpu) != len(mem):
        raise ValueError(
            f"CPU and memory traces must have equal length (received cpu={len(cpu)}, mem={len(mem)})"
        )

    # 1. Classify workload pattern
    classification = classify_trace(classifier_bundle, cpu, mem)
    pattern = classification["majority_label"]

    if pattern not in forecaster_bundle:
        raise KeyError(f"Predicted pattern '{pattern}' not in forecaster bundle")

    entry = forecaster_bundle[pattern]
    model_type = entry["model_type"]

    # 2. Instantiate and predict
    if refit_to_recent:
        model_cls = model_registry_for(pattern)[model_type]
        fitted_model = model_cls().fit(cpu)
    else:
        fitted_model = entry["model"]

    raw_forecast = np.asarray(fitted_model.predict(horizon), dtype=float)
    forecast = np.clip(raw_forecast, 0, None)

    return {
        "predicted_pattern": pattern,
        "majority_share": classification["majority_share"],
        "window_predictions": classification["window_predictions"],
        "model_type": model_type,
        "forecast": forecast,
        "forecast_mean_mc": float(forecast.mean()),
        "forecast_max_mc": float(forecast.max()),
        "horizon_steps": horizon,
        "step_seconds": 15,
    }


# ----------------------------------------------------------------------
# Multi-Run Dataset Evaluation (Stratified Walk-Forward Evaluation)
# ----------------------------------------------------------------------
def load_multi_run_data(dataset_path: Path, project_dir: Path):
    if dataset_path.is_file() and dataset_path.name == "split_mapping.json":
        split_file = dataset_path
    elif (dataset_path / "split_mapping.json").exists():
        split_file = dataset_path / "split_mapping.json"
    elif (dataset_path / "training_datasets/k8sight_cpu_memory_v1/split_mapping.json").exists():
        split_file = dataset_path / "training_datasets/k8sight_cpu_memory_v1/split_mapping.json"
    elif (project_dir / "dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/split_mapping.json").exists():
        split_file = project_dir / "dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/split_mapping.json"
    else:
        fail(f"Could not locate split_mapping.json from {dataset_path}")

    split_info = json.loads(split_file.read_text())
    train_run_ids = split_info["train_runs"]["run_ids"]
    test_run_ids = split_info["test_runs"]["run_ids"]

    overlap = set(train_run_ids) & set(test_run_ids)
    if overlap:
        fail(f"Data leakage detected: runs present in both train and test partitions: {overlap}")

    acceptance_dir = project_dir / "dataset_schema_v1/acceptance_records"
    if not acceptance_dir.is_dir():
        fail(f"Acceptance records directory not found: {acceptance_dir}")

    acceptance_map = {}
    for rec_file in acceptance_dir.glob("*.json"):
        rec = json.loads(rec_file.read_text())
        acceptance_map[rec["run_id"]] = rec

    run_series = {}
    insufficient_runs = []
    all_ids = train_run_ids + test_run_ids

    for rid in all_ids:
        if rid not in acceptance_map:
            fail(f"Run {rid} has no acceptance record in {acceptance_dir}")
        rec = acceptance_map[rid]
        pattern = rec["pattern"]
        if pattern not in CLASS_ORDER:
            fail(f"Run {rid} has invalid pattern {pattern}")

        obs_path = project_dir / rec["designated_output_path"] / "observations.csv"
        if not obs_path.exists():
            fail(f"Observations file not found for run {rid}: {obs_path}")

        with open(obs_path, newline="") as f:
            reader = list(csv.DictReader(f))

        active_rows = [r for r in reader if r.get("sample_phase") == "active"]
        pre_start_count = sum(1 for r in reader if r.get("sample_phase") == "pre_start")
        cooldown_count = sum(1 for r in reader if r.get("sample_phase") == "cooldown")

        if len(active_rows) < MIN_TRAIN + HORIZON:
            insufficient_runs.append({
                "run_id": rid,
                "pattern": pattern,
                "active_samples": len(active_rows),
                "min_required": MIN_TRAIN + HORIZON,
            })
            continue

        times = [datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")) for r in active_rows]
        dts = [(times[i+1] - times[i]).total_seconds() for i in range(len(times) - 1)]
        gaps = [dt for dt in dts if abs(dt - STEP_SECONDS) > STEP_TOLERANCE]
        if gaps:
            fail(f"Run {rid} contains irregular active interval(s): {gaps}")

        cpus = np.array([float(r["cpu_usage_cores"]) * 1000.0 for r in active_rows], dtype=float)
        if (cpus < 0).any():
            fail(f"Run {rid} contains negative CPU values")

        run_series[rid] = {
            "run_id": rid,
            "pattern": pattern,
            "split": "train" if rid in train_run_ids else "test",
            "y": cpus,
            "timestamps": [r["timestamp_utc"] for r in active_rows],
            "total_rows": len(reader),
            "pre_start_count": pre_start_count,
            "active_count": len(active_rows),
            "cooldown_count": cooldown_count,
            "obs_path": str(obs_path),
            "obs_sha256": sha256(obs_path),
        }

    return split_info, train_run_ids, test_run_ids, run_series, insufficient_runs, split_file


def walk_forward_multi_run(run_series: dict, split_filter: str):
    rows = []
    origins_count = 0
    for rid, rdata in run_series.items():
        if rdata["split"] != split_filter:
            continue
        p = rdata["pattern"]
        y = rdata["y"]
        n = len(y)
        registry = model_registry_for(p)
        max_origin = n - HORIZON - 1
        for origin in range(MIN_TRAIN - 1, max_origin + 1):
            train = y[:origin + 1]
            actual = y[origin + 1: origin + 1 + HORIZON]
            for mname, mcls in registry.items():
                model = mcls().fit(train)
                pred = np.asarray(model.predict(HORIZON), dtype=float)
                for h in range(HORIZON):
                    rows.append({
                        "split": split_filter,
                        "run_id": rid,
                        "pattern": p,
                        "origin": origin,
                        "origin_timestamp": rdata["timestamps"][origin],
                        "horizon_step": h + 1,
                        "model": mname,
                        "actual": float(actual[h]),
                        "predicted": float(pred[h]),
                        "abs_error": float(abs(actual[h] - pred[h])),
                        "sq_error": float((actual[h] - pred[h]) ** 2),
                    })
            origins_count += 1
    return pd.DataFrame(rows), origins_count


def select_models_from_train(train_df: pd.DataFrame):
    selected_models = {}
    train_metrics = {}
    for p in CLASS_ORDER:
        sub = train_df[train_df["pattern"] == p]
        agg = sub.groupby("model").agg(
            mae=("abs_error", "mean"),
            rmse=("sq_error", lambda s: float(np.sqrt(s.mean())))
        ).reset_index()
        best_mae = agg["mae"].min()
        within_margin = agg[agg["mae"] <= best_mae * (1 + TIE_MARGIN)]["model"].tolist()
        order = {m: i for i, m in enumerate(SIMPLICITY_ORDER)}
        selected = sorted(within_margin, key=lambda m: order.get(m, 99))[0]
        selected_models[p] = selected
        train_metrics[p] = {
            "selected": selected,
            "best_mae": float(best_mae),
            "all_models": {
                row["model"]: {"mae": float(row["mae"]), "rmse": float(row["rmse"])}
                for _, row in agg.iterrows()
            }
        }
    return selected_models, train_metrics


def evaluate_test_partition(test_df: pd.DataFrame, selected_models: dict):
    per_pattern_test = {}
    per_step = {}
    for p in CLASS_ORDER:
        sel = selected_models[p]
        sub = test_df[(test_df["pattern"] == p) & (test_df["model"] == sel)]
        mae = float(sub["abs_error"].mean())
        rmse = float(np.sqrt(sub["sq_error"].mean()))

        naive_sub = test_df[(test_df["pattern"] == p) & (test_df["model"] == "naive")]
        n_mae = float(naive_sub["abs_error"].mean())
        n_rmse = float(np.sqrt(naive_sub["sq_error"].mean()))

        step_mae = sub.groupby("horizon_step")["abs_error"].mean().to_dict()
        per_step[p] = {int(k): float(v) for k, v in step_mae.items()}

        agg = test_df[test_df["pattern"] == p].groupby("model").agg(
            mae=("abs_error", "mean"),
            rmse=("sq_error", lambda s: float(np.sqrt(s.mean())))
        ).reset_index()
        all_test = {
            row["model"]: {"mae": float(row["mae"]), "rmse": float(row["rmse"])}
            for _, row in agg.iterrows()
        }

        per_pattern_test[p] = {
            "selected": sel,
            "mae": mae,
            "rmse": rmse,
            "naive_mae": n_mae,
            "naive_rmse": n_rmse,
            "all_models": all_test,
        }

    selected_test_rows = pd.concat([
        test_df[(test_df["pattern"] == p) & (test_df["model"] == selected_models[p])]
        for p in CLASS_ORDER
    ])
    naive_test_rows = test_df[test_df["model"] == "naive"]

    overall = {
        "pooled_mae": float(selected_test_rows["abs_error"].mean()),
        "macro_mae": float(np.mean([per_pattern_test[p]["mae"] for p in CLASS_ORDER])),
        "pooled_rmse": float(np.sqrt(selected_test_rows["sq_error"].mean())),
        "macro_rmse": float(np.mean([per_pattern_test[p]["rmse"] for p in CLASS_ORDER])),
        "naive_pooled_mae": float(naive_test_rows["abs_error"].mean()),
        "naive_macro_mae": float(np.mean([per_pattern_test[p]["naive_mae"] for p in CLASS_ORDER])),
        "naive_pooled_rmse": float(np.sqrt(naive_test_rows["sq_error"].mean())),
        "naive_macro_rmse": float(np.mean([per_pattern_test[p]["naive_rmse"] for p in CLASS_ORDER])),
    }

    return per_pattern_test, per_step, overall


def write_multi_run_readme(path: Path, ctx: dict):
    lines = [
        "# K8sight - CPU Forecaster (Stratified Run-Level Walk-Forward Evaluation)",
        "",
        "Produced by `forecast_workload.py --dataset dataset_schema_v1/...`. Evaluates CPU forecasting across",
        "15 accepted Day 4–5 runs using a stratified run-level train/test partition with zero run overlap.",
        "",
        "## Evaluation Design & Methodology",
        "- **Target metric**: `cpu_millicores` (memory is not forecast).",
        f"- **Forecast horizon**: {HORIZON} steps = {HORIZON * STEP_SECONDS} seconds (15-second cadence).",
        "- **Partitioning**: Stratified run-level partition (10 Train runs / 5 Held-out Test runs).",
        "- **Phase isolation**: Strictly evaluates active workload observations. Pre-start baseline",
        "  and cooldown observations are strictly excluded to avoid distribution mixing.",
        "- **Run boundary isolation**: Windows and walk-forward sequences never cross run boundaries.",
        "- **Model selection**: Evaluated on the train partition; selects simplest model within 5% tie margin of best MAE.",
        "- **Held-out testing**: Selected models and candidate baselines are evaluated on independent held-out runs (1 per class).",
        "",
        "## Held-Out Test Partition Results (60-second Horizon)",
        "",
        "| Workload Class | Test Run ID | Selected Model | Test MAE | Test RMSE | Naive MAE | Naive RMSE |",
        "| :--- | :--- | :--- | :---:| :---:| :---:| :---:|",
    ]
    for p in CLASS_ORDER:
        res = ctx["per_pattern_test"][p]
        test_rid = ctx["test_runs_by_pattern"][p]
        lines.append(
            f"| `{p}` | `{test_rid}` | **{res['selected']}** | {res['mae']:.2f} mc | {res['rmse']:.2f} mc | {res['naive_mae']:.2f} mc | {res['naive_rmse']:.2f} mc |"
        )

    overall = ctx["overall_test"]
    lines += [
        "",
        "### Overall Held-Out Summary",
        f"- **Pooled Test MAE**: **{overall['pooled_mae']:.2f} mc** (vs Naive: {overall['naive_pooled_mae']:.2f} mc)",
        f"- **Macro Test MAE**: **{overall['macro_mae']:.2f} mc** (vs Naive: {overall['naive_macro_mae']:.2f} mc)",
        f"- **Pooled Test RMSE**: **{overall['pooled_rmse']:.2f} mc** (vs Naive: {overall['naive_pooled_rmse']:.2f} mc)",
        f"- **Macro Test RMSE**: **{overall['macro_rmse']:.2f} mc** (vs Naive: {overall['naive_macro_rmse']:.2f} mc)",
        "",
        "## Per-Step Test MAE (Lead-Time Error Progression)",
        "",
        "| Workload Class | Step 1 (15s) | Step 2 (30s) | Step 3 (45s) | Step 4 (60s) |",
        "| :--- | :---:| :---:| :---:| :---:|",
    ]
    for p in CLASS_ORDER:
        steps = ctx["per_step"][p]
        lines.append(
            f"| `{p}` | {steps[1]:.2f} mc | {steps[2]:.2f} mc | {steps[3]:.2f} mc | {steps[4]:.2f} mc |"
        )

    lines += [
        "",
        "## Methodological Limitations",
        f"- **Forecast horizon**: Explicitly limited to {HORIZON * STEP_SECONDS}s (4 steps). Experimental runs are ~10 minutes total,",
        "  so longer horizons (15–20 minutes) cannot be backtested without collecting longer continuous runs.",
        "- **Test sample count**: The test partition holds out exactly 1 run per class (5 test runs total, 496 step predictions).",
        "- **Memory forecasting**: Memory forecasting is not implemented; memory sizing relies on empirical percentiles.",
        "- **Cluster scope**: Evaluation reflects Day 4–5 runs in this specific test environment; production traffic may exhibit different noise.",
        "",
        "## Generated Artifacts",
        "- `forecasters.joblib`: Dictionary of pattern -> fitted forecasting model for inference.",
        "- `metrics.json`: Train selection metrics, held-out test metrics, step errors, and limitations.",
        "- `walkforward_results.csv`: Row-level predictions for all walk-forward origins across train and test partitions.",
        "- `forecast_vs_actual.png`: Visual plot of observed test series vs forecasts.",
        "- `run_manifest.json`: Exact input files, hashes, and package versions.",
    ]
    path.write_text("\n".join(lines) + "\n")


def evaluate_multi_run_dataset(dataset_path: Path, out_dir: Path, project_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n=== 1/7 Loading accepted multi-run dataset and observations")
    split_info, train_run_ids, test_run_ids, run_series, insufficient_runs, split_file = load_multi_run_data(dataset_path, project_dir)
    print(f"    Loaded {len(run_series)} runs ({len(train_run_ids)} train, {len(test_run_ids)} test).")
    if insufficient_runs:
        print(f"    [WARN] Skipped {len(insufficient_runs)} insufficient runs: {insufficient_runs}")

    test_runs_by_pattern = {r["pattern"]: r["run_id"] for r in run_series.values() if r["split"] == "test"}

    print("\n=== 2/7 Running walk-forward backtest on Train partition")
    train_bt_df, train_origins = walk_forward_multi_run(run_series, "train")
    print(f"    Train origins evaluated: {train_origins}, predictions generated: {len(train_bt_df)}")

    print("\n=== 3/7 Model selection on Train partition")
    selected_models, train_metrics = select_models_from_train(train_bt_df)
    for p in CLASS_ORDER:
        m = train_metrics[p]
        print(f"    {p:<14} Best train MAE: {m['best_mae']:.2f} mc -> Selected: {m['selected']}")

    print("\n=== 4/7 Evaluating candidate and selected models on Held-Out Test partition")
    test_bt_df, test_origins = walk_forward_multi_run(run_series, "test")
    print(f"    Test origins evaluated: {test_origins}, predictions generated: {len(test_bt_df)}")

    per_pattern_test, per_step, overall_test = evaluate_test_partition(test_bt_df, selected_models)
    for p in CLASS_ORDER:
        r = per_pattern_test[p]
        print(f"    {p:<14} Selected: {r['selected']:<15} Test MAE: {r['mae']:.2f} mc  RMSE: {r['rmse']:.2f} mc  (Naive MAE: {r['naive_mae']:.2f} mc)")

    print(f"\n    Overall Held-Out Test: Pooled MAE={overall_test['pooled_mae']:.2f} mc, Macro MAE={overall_test['macro_mae']:.2f} mc")
    print(f"                           Pooled RMSE={overall_test['pooled_rmse']:.2f} mc, Macro RMSE={overall_test['macro_rmse']:.2f} mc")

    print("\n=== 5/7 Fitting deployment model bundle on Training partition")
    bundle = {}
    for p in CLASS_ORDER:
        train_runs_p = [r for r in run_series.values() if r["split"] == "train" and r["pattern"] == p]
        train_runs_p.sort(key=lambda x: x["run_id"])
        latest_run = train_runs_p[-1]
        y_train_latest = latest_run["y"]

        registry = model_registry_for(p)
        model_cls = registry[selected_models[p]]
        model = model_cls().fit(y_train_latest)

        bundle[p] = {
            "model": model,
            "model_type": selected_models[p],
            "target": "cpu_millicores",
            "horizon": HORIZON,
            "step_seconds": STEP_SECONDS,
            "n_points": len(y_train_latest),
            "trained_on_run_id": latest_run["run_id"],
            "train_runs_for_pattern": [r["run_id"] for r in train_runs_p],
            "fit_note": "fitted on active CPU series of the latest accepted training run",
        }
        print(f"    {p:<14} Fitted {selected_models[p]} on {latest_run['run_id']} ({len(y_train_latest)} points)")

    joblib.dump(bundle, out_dir / "forecasters.joblib")

    all_bt_df = pd.concat([train_bt_df, test_bt_df], ignore_index=True)
    all_bt_df.to_csv(out_dir / "walkforward_results.csv", index=False)

    if HAVE_MPL:
        fig, axes = plt.subplots(len(CLASS_ORDER), 1, figsize=(8, 3 * len(CLASS_ORDER)))
        for ax, p in zip(axes, CLASS_ORDER):
            test_run_data = next(r for r in run_series.values() if r["split"] == "test" and r["pattern"] == p)
            y_test = test_run_data["y"]
            x = np.arange(len(y_test))
            ax.plot(x, y_test, label=f"observed ({test_run_data['run_id']})", color="tab:blue")

            fut = bundle[p]["model"].predict(HORIZON)
            xf = np.arange(len(y_test), len(y_test) + HORIZON)
            ax.plot(xf, fut, "o--", label=f"{bundle[p]['model_type']} forecast", color="tab:orange")
            ax.set_title(f"{p} (Selected: {bundle[p]['model_type']}, Test MAE: {per_pattern_test[p]['mae']:.2f} mc)")
            ax.set_xlabel("15s samples")
            ax.set_ylabel("CPU (millicores)")
            ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out_dir / "forecast_vs_actual.png", dpi=150)
        plt.close(fig)

    metrics = {
        "target": "cpu_millicores",
        "horizon_steps": HORIZON,
        "horizon_seconds": HORIZON * STEP_SECONDS,
        "min_train_points": MIN_TRAIN,
        "seasonal_period_steps": SEASONAL_PERIOD,
        "selection_rule": f"lowest MAE; within {TIE_MARGIN*100:.0f}% -> simplest model ({' > '.join(SIMPLICITY_ORDER)})",
        "validation": {
            "scheme": "stratified run-level walk-forward evaluation (10 train runs, 5 held-out test runs)",
            "train_runs_count": len(train_run_ids),
            "test_runs_count": len(test_run_ids),
            "train_run_ids": sorted(train_run_ids),
            "test_run_ids": sorted(test_run_ids),
            "train_backtest_predictions": len(train_bt_df),
            "test_backtest_predictions": len(test_bt_df),
            "zero_run_overlap": True,
            "phase_isolation": "active phase only (pre_start baseline and cooldown excluded)",
        },
        "per_pattern": {
            p: {
                "selected": selected_models[p],
                "mae": per_pattern_test[p]["mae"],
                "rmse": per_pattern_test[p]["rmse"],
                "naive_mae": per_pattern_test[p]["naive_mae"],
                "naive_rmse": per_pattern_test[p]["naive_rmse"],
                "train_mae": train_metrics[p]["best_mae"],
                "test_run_id": test_runs_by_pattern[p],
                "all_models": per_pattern_test[p]["all_models"],
            }
            for p in CLASS_ORDER
        },
        "overall_test_metrics": overall_test,
        "per_horizon_step_mae_selected_model": per_step,
        "phase_and_gap_handling": {
            "phase_filtering": "Only observations with sample_phase == 'active' were included. Baseline (pre_start) and cooldown observations were strictly excluded.",
            "cadence_validation": "Uniform 15s sampling verified across all runs.",
            "run_isolation": "Walk-forward evaluation executed strictly within each run; windows never crossed run boundaries.",
            "insufficient_runs_skipped": insufficient_runs,
        },
        "limitations": [
            f"Forecast horizon is explicitly limited to {HORIZON * STEP_SECONDS}s (4 steps at 15s cadence); longer horizons (15-20 min) are not evaluated due to ~10 minute run lengths.",
            "Test partition holds out exactly 1 run per workload class (5 test runs total, 496 test step predictions).",
            "Memory forecasting is not implemented; memory sizing continues to rely on empirical percentiles.",
            "Evaluation reflects experimental runs on this cluster setup; production traffic generalisation remains unverified.",
        ],
    }

    (out_dir / "metrics.json").write_text(json.dumps(jsonable(metrics), indent=2))

    manifest = {
        "dataset_split_mapping": str(split_file),
        "dataset_split_sha256": sha256(split_file),
        "source_runs_count": len(run_series),
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "statsmodels": statsmodels.__version__,
        "joblib": joblib.__version__,
        "seed": SEED,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))

    print("\n=== 6/7 Writing README report")
    write_multi_run_readme(out_dir / "README.md", {
        "per_pattern_test": per_pattern_test,
        "test_runs_by_pattern": test_runs_by_pattern,
        "overall_test": overall_test,
        "per_step": per_step,
    })

    print("\n=== 7/7 Verifying outputs")
    expected = ["forecasters.joblib", "metrics.json", "walkforward_results.csv", "run_manifest.json", "README.md"]
    if HAVE_MPL:
        expected.append("forecast_vs_actual.png")

    ok = True
    for name in expected:
        p = out_dir / name
        good = p.exists() and p.stat().st_size > 0
        ok &= good
        print(f"    {'OK ' if good else 'BAD'} {name} ({p.stat().st_size if p.exists() else 0} bytes)")

    reloaded = joblib.load(out_dir / "forecasters.joblib")
    for p in CLASS_ORDER:
        pred = reloaded[p]["model"].predict(HORIZON)
        pred_ok = len(pred) == HORIZON and np.all(np.isfinite(pred))
        ok &= pred_ok
        print(f"    {'OK ' if pred_ok else 'BAD'} reloaded model for {p}: {reloaded[p]['model_type']}")

    print("\n" + "=" * 64)
    print("Multi-run CPU forecasting evaluation complete!")
    print(f"Outputs written to: {out_dir}")
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-dir", default=str(Path.home() / "k8sight-locust"))
    ap.add_argument("--input-csv", default="combined_all_patterns_ml.csv",
                    help="Filename (relative to --project-dir) or full path of the input CSV. "
                         "Default: combined_all_patterns_ml.csv (the corrected, ML-ready dataset).")
    ap.add_argument("--dataset", "--dataset-path", dest="dataset_path", default=None,
                    help="Path to dataset_schema_v1 or split_mapping.json for multi-run stratified evaluation.")
    ap.add_argument("--output-dir", default=None,
                    help="Directory to save forecaster bundle and evaluation artifacts (defaults to forecast_output_v1 when --dataset is provided, forecast_output otherwise).")
    ap.add_argument("--seasonal-period", type=int, default=8,
                    help="Seasonal period in samples for periodic forecasting (default: 8 = 120s).")
    args = ap.parse_args()
    project = Path(args.project_dir).expanduser().resolve()

    import forecasting_models
    forecasting_models.SEASONAL_PERIOD = args.seasonal_period

    if args.dataset_path:
        dataset_path = Path(args.dataset_path).expanduser().resolve()
        out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (project / "forecast_output_v1")
        return evaluate_multi_run_dataset(dataset_path, out_dir, project)

    input_arg = Path(args.input_csv)
    input_csv = input_arg if input_arg.is_absolute() else project / input_arg
    out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (project / "forecast_output")
    if not project.is_dir():
        fail(f"Project directory not found: {project}")
    out_dir.mkdir(exist_ok=True)
    csv_before = {p.name: sha256(p) for p in project.glob("*.csv")}

    stage("1/6 Loading and validating data")
    df = load_and_validate(input_csv)
    input_sha = sha256(input_csv)
    print(f"    {len(df)} rows across {df['pattern'].nunique()} patterns")

    stage("2/6 Building per-pattern gap-aware segments")
    segments, seg_notes = build_segments(df)
    for n in seg_notes:
        print(f"    note: {n}")
    for p in CLASS_ORDER:
        sizes = [s["n"] for s in segments[p]]
        tag = f" (split into {len(sizes)} segments: {sizes})" if len(sizes) > 1 else ""
        print(f"    {p:<14}{sum(sizes):>4} points total{tag}")

    stage("3/6 Walk-forward backtest per pattern (never across a gap)")
    per_pattern, bt_frames = {}, []
    for p in CLASS_ORDER:
        bt, n_origins, usable_segs, skipped_segs = walk_forward_backtest(p, segments[p])
        bt_frames.append(bt)
        selected, agg = select_model(bt)
        naive_mae = agg["naive"]["mae"]
        print(f"    {p:<14}origins={n_origins:<4}segs_used={usable_segs:<3}", end="")
        for m in sorted(agg):
            print(f"{m}={agg[m]['mae']:.2f}  ", end="")
        print(f"-> selected: {selected}")
        if skipped_segs:
            print(f"        skipped (too short for MIN_TRAIN+HORIZON={MIN_TRAIN + HORIZON}): {skipped_segs}")
        per_pattern[p] = {"selected": selected, "mae": agg[selected]["mae"],
                          "rmse": agg[selected]["rmse"], "naive_mae": naive_mae,
                          "all_models": agg, "n_origins": n_origins,
                          "n_segments": len(segments[p]), "segments_used_in_backtest": usable_segs,
                          "segments_skipped": skipped_segs,
                          "segment_sizes": [s["n"] for s in segments[p]]}
    backtest_all = pd.concat(bt_frames, ignore_index=True)
    backtest_all.to_csv(out_dir / "walkforward_results.csv", index=False)

    stage("4/6 Per-horizon-step error for each selected model")
    per_step = {}
    for p in CLASS_ORDER:
        sel = per_pattern[p]["selected"]
        sub = backtest_all[(backtest_all["pattern"] == p) & (backtest_all["model"] == sel)]
        step_mae = sub.groupby("horizon_step")["abs_error"].mean().to_dict()
        per_step[p] = {int(k): float(v) for k, v in step_mae.items()}
        print(f"    {p:<14}" + "  ".join(f"h{h}={step_mae[h]:.2f}" for h in sorted(step_mae)))

    stage("5/6 Fitting final models on the LATEST segment and saving artefacts")
    bundle = {}
    for p in CLASS_ORDER:
        latest = segments[p][-1]          # chronologically last continuous segment
        y_latest = latest["y"]
        registry = model_registry_for(p)
        mcls = registry[per_pattern[p]["selected"]]
        model = mcls().fit(y_latest)
        bundle[p] = {"model": model, "model_type": per_pattern[p]["selected"],
                    "n_points": len(y_latest), "n_segments_total": len(segments[p]),
                    "used_segment_index": len(segments[p]) - 1,
                    "fit_note": "fitted on the latest continuous (gap-free) segment only",
                    "target": "cpu_millicores", "horizon": HORIZON, "step_seconds": STEP_SECONDS}
        print(f"    {p:<14}fit on latest segment ({len(y_latest)} points"
              f"{', of ' + str(len(segments[p])) + ' segments' if len(segments[p]) > 1 else ''})")
    joblib.dump(bundle, out_dir / "forecasters.joblib")

    if HAVE_MPL:
        fig, axes = plt.subplots(len(CLASS_ORDER), 1, figsize=(8, 3 * len(CLASS_ORDER)))
        for ax, p in zip(axes, CLASS_ORDER):
            y = segments[p][-1]["y"]      # plot the same latest segment the final model used
            x = np.arange(len(y))
            ax.plot(x, y, label="observed (latest segment)", color="tab:blue")
            fut = bundle[p]["model"].predict(HORIZON)
            xf = np.arange(len(y), len(y) + HORIZON)
            ax.plot(xf, fut, "o--", label=f"{bundle[p]['model_type']} forecast", color="tab:orange")
            title = f"{p} (selected: {bundle[p]['model_type']})"
            if len(segments[p]) > 1:
                title += f" - latest of {len(segments[p])} segments (gap in earlier data)"
            ax.set_title(title)
            ax.set_xlabel("15s samples")
            ax.set_ylabel("CPU (millicores)")
            ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out_dir / "forecast_vs_actual.png", dpi=150)
        plt.close(fig)
    else:
        print("    [note] matplotlib not installed; skipped forecast_vs_actual.png")

    metrics = {
        "target": "cpu_millicores", "horizon_steps": HORIZON, "horizon_seconds": HORIZON * STEP_SECONDS,
        "min_train_points": MIN_TRAIN, "seasonal_period_steps": SEASONAL_PERIOD,
        "selection_rule": f"lowest MAE; within {TIE_MARGIN*100:.0f}% -> simplest model "
                          f"({' > '.join(SIMPLICITY_ORDER)})",
        "per_pattern": {p: {k: v for k, v in d.items() if k != "all_models"} | {"all_models": d["all_models"]}
                        for p, d in per_pattern.items()},
        "per_horizon_step_mae_selected_model": per_step,
        "gap_handling": {
            "method": "Each pattern's series is split into continuous, gap-free segments wherever the "
                     "gap between consecutive timestamps deviates from the 15s step by more than "
                     f"{STEP_TOLERANCE}s. Walk-forward training and forecasting never cross a segment "
                     "boundary - a gap is never bridged, and is never treated as if it were a normal 15s step.",
            "segments_too_short_are_skipped": f"Any segment with fewer than MIN_TRAIN+HORIZON="
                                              f"{MIN_TRAIN + HORIZON} points is excluded from the backtest.",
            "final_model_uses_latest_segment_only": "The model saved to forecasters.joblib is fit only on "
                                                    "each pattern's most recent continuous segment - the "
                                                    "freshest usable history - not on earlier segments before a gap.",
            "notes": seg_notes if seg_notes else ["No timestamp gaps detected in this input."],
            "per_pattern_segments": {p: {"n_segments": per_pattern[p]["n_segments"],
                                        "segment_sizes": per_pattern[p]["segment_sizes"],
                                        "segments_skipped_in_backtest": per_pattern[p]["segments_skipped"],
                                        "final_model_segment_size": bundle[p]["n_points"]}
                                     for p in CLASS_ORDER},
        },
        "limitations": [
            "One run per pattern: backtest shows within-run generalisation only.",
            f"Horizon is {HORIZON * STEP_SECONDS}s, not the original 15-20 minute target "
            "(runs are under 10 minutes long).",
            "Selected-model error is somewhat optimistic (selection and reporting share the same backtest).",
            "Per-pattern models assume the pattern is already known at forecast time.",
            "random_spike (and any other pattern with a real Prometheus gap) has less usable history for "
            "the final model than its raw row count suggests, because only the latest gap-free segment is used.",
        ],
    }
    (out_dir / "metrics.json").write_text(json.dumps(jsonable(metrics), indent=2))
    manifest = {"input_csv": str(input_csv), "input_csv_name": input_csv.name, "input_sha256": input_sha,
                "python": platform.python_version(), "pandas": pd.__version__,
                "numpy": np.__version__, "statsmodels": statsmodels.__version__,
                "joblib": joblib.__version__, "seed": SEED}
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))

    file_descriptions = {
        "forecasters.joblib": "dict of pattern -> fitted forecasting model (predict(h) -> next h CPU values)",
        "walkforward_results.csv": "every backtest prediction: pattern, origin, horizon step, model, actual, predicted",
        "metrics.json": "MAE/RMSE per pattern per model, selected model, per-horizon-step error, limitations",
        "forecast_vs_actual.png": "observed series + selected model's forecast, one panel per pattern",
        "run_manifest.json": "input hash and library versions",
        "README.md": "this document",
    }
    stage("6/6 Writing README and verifying outputs")
    write_readme(out_dir / "README.md", {"input_sha": input_sha, "input_name": input_csv.name,
                                         "per_pattern": per_pattern, "seg_notes": seg_notes,
                                         "file_descriptions": file_descriptions})
    expected = list(file_descriptions)
    if not HAVE_MPL:
        expected.remove("forecast_vs_actual.png")
    ok = True
    for name in expected:
        p = out_dir / name
        good = p.exists() and p.stat().st_size > 0
        ok &= good
        print(f"    {'OK ' if good else 'BAD'} {name} ({p.stat().st_size if p.exists() else 0} bytes)")
    reloaded = joblib.load(out_dir / "forecasters.joblib")
    demo = reloaded["periodic"]["model"].predict(HORIZON)
    demo_ok = len(demo) == HORIZON and np.isfinite(demo).all()
    print(f"    reloaded model predicts {HORIZON} finite values   : {'OK' if demo_ok else 'BAD'}")
    csv_after = {p.name: sha256(p) for p in project.glob("*.csv")}
    unchanged = csv_before == csv_after
    print(f"    {len(csv_after)} CSV files in project unchanged (SHA-256): {'OK' if unchanged else 'BAD'}")
    ok &= demo_ok and unchanged

    print("\n" + "=" * 64)
    for p in CLASS_ORDER:
        r = per_pattern[p]
        print(f"{p:<14} selected={r['selected']:<15} MAE={r['mae']:.2f} mc  "
              f"(naive reference MAE={r['naive_mae']:.2f} mc)")
    print(f"\nOutputs: {out_dir}")
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    main()
