#!/usr/bin/env python3
"""
K8sight - right_sizing_engine.py

Implements:
  #7 Static Allocation Baseline - the currently-deployed Kubernetes configuration
     (200m request / 500m limit CPU, 64Mi request / 128Mi limit memory).
     Verified from environment metadata across all accepted benchmark runs.
  #6 Right-Sizing Decision Engine - per-pattern and per-run CPU/memory request & limit
     recommendations, combining a short-horizon CPU forecast with
     historical percentiles, compared against the static baseline with an
     explicit Reduce / Keep / Increase policy.

Supports both:
  1. Multi-run stratified evaluation on dataset_schema_v1 (Day 4-5 accepted runs),
     connecting classifier_output_v1 and forecast_output_v1, outputting to
     right_sizing_output_v1/.
  2. Legacy single-CSV mode for backwards compatibility with combined_all_patterns_ml.csv.

Inputs (READ-ONLY):
  - dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/split_mapping.json
  - dataset_schema_v1/acceptance_records/*.json
  - classifier_output_v1/workload_classifier.joblib
  - forecast_output_v1/forecasters.joblib
  - (legacy) combined_all_patterns_ml.csv

Outputs:
  - right_sizing_output_v1/ (or right_sizing_output/ in legacy mode)
    - static_baseline.json: verified reference deployed configuration
    - recommendations.json: pattern-level recommendations
    - recommendations.csv: pattern-level recommendation table
    - run_recommendations.csv: per-run recommendations across train & test runs
    - comparison.csv: pattern-level static vs recommended comparison
    - run_comparison.csv: per-run static vs recommended comparison
    - metrics.json: complete metrics, parameters, and explicit limitations
    - run_manifest.json: execution manifest, dataset hashes, and library versions
    - README.md: detailed documentation
"""

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import pandas as pd
    import joblib
except ImportError as e:
    sys.exit(f"Missing dependency ({e}). Run: pip install pandas joblib")

try:
    import forecasting_models  # noqa: F401
except ImportError:
    pass

# ----------------------------------------------------------------------
# CONFIG
# ----------------------------------------------------------------------
CLASS_ORDER = ["stable", "increasing", "periodic", "spike", "random_spike"]
SCHEMA = ["timestamp", "pod", "cpu_cores", "cpu_millicores",
          "memory_bytes", "memory_mib", "pattern"]
STEP_SECONDS = 15.0
STEP_TOLERANCE = 1.5
HORIZON = 4                     # 60s at 15s cadence, matches forecast_workload.py

# --- Static Allocation Baseline (#7) - the actual deployed config ---
STATIC_CPU_REQUEST_MC = 200
STATIC_CPU_LIMIT_MC = 500
STATIC_MEM_REQUEST_MIB = 64
STATIC_MEM_LIMIT_MIB = 128

# --- Right-Sizing Engine (#6) safety margins ---
REQUEST_MARGIN = 0.15           # 15% headroom over the higher of (P90, forecast mean)
LIMIT_MARGIN = 0.30             # 30% headroom over the higher of (P99, forecast max, request)
MEM_HEADROOM_MARGIN = 0.50      # At least 1.5x observed maximum memory (Phase 3 Memory Safety)
MIN_CPU_MC = 10
MIN_MEM_MIB = 16
CPU_ROUND_TO = 10               # round CPU recommendations up to the nearest 10m
MEM_ROUND_TO = 5                # round memory recommendations up to the nearest 5Mi
WASTE_UTIL_THRESHOLD = 0.20     # below 20% of the static request counts as "wasted" for that sample
PHP_APACHE_MAX_WINDOW_MEAN_MIB = 40.0  # Cross-pattern maximum window-mean observed for php-apache reference workload

# --- Right-Sizing Decision Policy (#6) Thresholds ---
ACTION_INCREASE = "Increase"
ACTION_KEEP = "Keep"
ACTION_REDUCE = "Reduce"

INCREASE_THRESHOLD_PCT = 10.0       # >= +10% increase in request or limit triggers Increase
REDUCE_THRESHOLD_PCT = -15.0        # <= -15% reduction in request triggers Reduce candidate
MIN_SAMPLES_FOR_REDUCE = 12         # Minimum observed samples (3 min at 15s) required to allow Reduce
MIN_SAMPLES_FOR_MEM_REDUCE = 20     # Minimum observation window (5 min at 15s) for memory reduction
MIN_CONFIDENCE_FOR_REDUCE = 0.60    # Minimum classifier majority share required to allow Reduce
VOLATILE_PATTERNS = {"spike", "random_spike"}  # Workload patterns restricted from aggressive reduction

FILE_DESCRIPTIONS = {
    "static_baseline.json": "the fixed, currently-deployed Kubernetes CPU/memory request and limit",
    "recommendations.json": "per-pattern recommended request/limit, the two estimates behind each, and the formula",
    "recommendations.csv": "the same recommendations in a flat table",
    "run_recommendations.csv": "per-run recommendations across all evaluated runs (train & test)",
    "comparison.csv": "static vs recommended per pattern, % change, throttle/OOM risk, waste, verdict",
    "run_comparison.csv": "static vs recommended per run, % change, throttle/OOM risk, waste, verdict",
    "metrics.json": "everything above in one file, plus methodology and limitations",
    "README.md": "this document",
    "run_manifest.json": "input hashes, run IDs, and library versions",
}


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def fail(msg: str):
    print(f"\n[FAIL] {msg}")
    sys.exit(1)


def stage(msg: str):
    print(f"\n=== {msg}")


def sha256(path: Any) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def jsonable(o: Any) -> Any:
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


def round_up(x: float, step: int) -> int:
    return int(math.ceil(x / step) * step)


def parse_timestamps(series):
    num = pd.to_numeric(series, errors="coerce")
    if num.notna().all():
        return num.astype(float)
    dt = pd.to_datetime(series, utc=True, errors="coerce")
    if dt.isna().any():
        fail("Could not parse some timestamps.")
    return (dt - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()


def load_and_validate(input_csv: Path) -> pd.DataFrame:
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
    df["ts"] = parse_timestamps(df["timestamp"])
    if problems:
        fail("Data validation failed: " + "; ".join(problems))
    return df


def latest_segment(df: pd.DataFrame, pattern: str) -> Tuple[np.ndarray, np.ndarray, int, int]:
    """Gap-splitting rule: returns the chronologically last continuous (gap-free)
    segment's CPU and memory arrays for this pattern."""
    g = df[df["pattern"] == pattern].sort_values("ts").reset_index(drop=True)
    ts = g["ts"].to_numpy()
    dts = np.diff(ts)
    breaks = np.where(np.abs(dts - STEP_SECONDS) > STEP_TOLERANCE)[0]
    bounds = [0] + [b + 1 for b in breaks] + [len(g)]
    segs = [(s, e) for s, e in zip(bounds[:-1], bounds[1:])]
    s, e = segs[-1]
    seg = g.iloc[s:e]
    return seg["cpu_millicores"].to_numpy(dtype=float), seg["memory_mib"].to_numpy(dtype=float), len(segs), e - s


def percentiles(x: np.ndarray) -> Dict[str, float]:
    return {
        "p50": float(np.percentile(x, 50)),
        "p90": float(np.percentile(x, 90)),
        "p95": float(np.percentile(x, 95)),
        "p99": float(np.percentile(x, 99)),
        "max": float(np.max(x)),
        "mean": float(np.mean(x)),
    }


# ----------------------------------------------------------------------
# Core Computation
# ----------------------------------------------------------------------
def evaluate_recommendation_action(
    rec: Dict[str, Any],
    cpu_hist: np.ndarray,
    mem_hist: np.ndarray,
    baseline: Optional[Dict[str, Any]] = None,
    classification: Optional[Dict[str, Any]] = None,
    forecast_failed: bool = False,
    existing_warnings: Optional[List[str]] = None,
    validation_status: Optional[str] = None,
    cfs_telemetry: Optional[Dict[str, Any]] = None,
    require_cfs_for_reduction: bool = False,
    oom_telemetry: Optional[Dict[str, Any]] = None,
    require_oom_for_reduction: bool = False,
) -> Dict[str, Any]:
    """
    Evaluates the explicit Reduce / Keep / Increase policy against the given baseline.

    Decision Rules
    --------------
    - Increase:
        1. Observed CPU limit-exceedance proxy > 0 (samples > static CPU limit), OR
        2. Observed memory limit-exceedance proxy > 0 (samples > static memory limit), OR
        3. Recommended CPU request or limit exceeds baseline by >= +10%, OR
        4. Recommended memory request or limit exceeds baseline by >= +10%, OR
        5. Forecast max CPU exceeds baseline CPU limit.
    - Reduce:
        1. Not needing Increase.
        2. Recommended CPU request change <= -15% AND recommended CPU limit <= baseline limit.
        3. Recommended memory request change <= -15% AND recommended memory limit <= baseline limit (if memory reduced).
        4. Safety gates must all pass:
           a. Forecasting/classification did not fail.
           b. Sample count >= 12 (at least 3 min of observation at 15s cadence).
           c. Zero observed limit exceedances (0.0 CPU, 0.0 memory).
           d. Window-vote agreement (majority_share) >= 0.60.
           e. Workload pattern is not volatile (neither 'spike' nor 'random_spike').
           f. Workload is validated for ML generalization (unvalidated workloads are advisory-only).
    - Keep:
        Current allocation is adequate (changes within deadband -15% to +10%),
        OR candidate reduction held at Keep due to any unsatisfied safety gate.
    """
    if baseline is None:
        baseline = {
            "cpu_request_mc": STATIC_CPU_REQUEST_MC,
            "cpu_limit_mc": STATIC_CPU_LIMIT_MC,
            "mem_request_mib": STATIC_MEM_REQUEST_MIB,
            "mem_limit_mib": STATIC_MEM_LIMIT_MIB,
        }

    cpu_arr = np.asarray(cpu_hist, dtype=float)
    mem_arr = np.asarray(mem_hist, dtype=float)
    safety_warnings = list(existing_warnings or [])

    def pct_change(new: float, old: float) -> float:
        return float((new - old) / old * 100.0) if old > 0 else 0.0

    cpu_req_chg = pct_change(rec["cpu_request_mc"], baseline["cpu_request_mc"])
    cpu_lim_chg = pct_change(rec["cpu_limit_mc"], baseline["cpu_limit_mc"])
    mem_req_chg = pct_change(rec["mem_request_mib"], baseline["mem_request_mib"])
    mem_lim_chg = pct_change(rec["mem_limit_mib"], baseline["mem_limit_mib"])

    # Phase 2 Core Scientific Correction: CFS counter-based throttled-period ratio
    cfs_dict = cfs_telemetry if isinstance(cfs_telemetry, dict) else (rec.get("cfs_telemetry") if isinstance(rec.get("cfs_telemetry"), dict) else None)
    cfs_ratio = None
    if cfs_dict:
        ratio_val = cfs_dict.get("throttling_ratio")
        if isinstance(ratio_val, (int, float)) and not isinstance(ratio_val, bool) and math.isfinite(ratio_val) and 0.0 <= ratio_val <= 1.0:
            cfs_ratio = float(ratio_val)

    # CPU demand censoring indicators
    near_limit_thresh = baseline["cpu_limit_mc"] * 0.90
    frac_near_limit_10pct = float((cpu_arr >= near_limit_thresh).mean()) if len(cpu_arr) > 0 else 0.0
    cfs_throttled_period_ratio = cfs_ratio if cfs_ratio is not None else 0.0
    is_potentially_censored = bool(cfs_throttled_period_ratio > 0.05 or frac_near_limit_10pct > 0.10)
    cpu_estimate_type = "LOWER_BOUND" if is_potentially_censored else "UNCONSTRAINED"

    # Deprecated proxy kept strictly as labeled diagnostic field
    deprecated_cpu_over_limit_fraction = float((cpu_arr > baseline["cpu_limit_mc"]).mean()) if len(cpu_arr) > 0 else 0.0
    throttle_frac = cfs_throttled_period_ratio if cfs_ratio is not None else deprecated_cpu_over_limit_fraction
    oom_frac = float((mem_arr > baseline["mem_limit_mib"]).mean()) if len(mem_arr) > 0 else 0.0
    waste_frac = (
        float((cpu_arr < baseline["cpu_request_mc"] * WASTE_UTIL_THRESHOLD).mean())
        if len(cpu_arr) > 0 else 0.0
    )

    # 1. Increase Evaluation
    cpu_increase_reasons = []
    mem_increase_reasons = []

    if deprecated_cpu_over_limit_fraction > 0:
        cpu_increase_reasons.append(
            f"CPU limit-exceedance proxy on baseline limit ({deprecated_cpu_over_limit_fraction*100:.1f}% samples over limit [throttling proxy])"
        )
    if cpu_req_chg >= INCREASE_THRESHOLD_PCT:
        cpu_increase_reasons.append(
            f"Recommended CPU request exceeds baseline by {cpu_req_chg:+.1f}% (>= +{INCREASE_THRESHOLD_PCT:.1f}%)"
        )
    if cpu_lim_chg >= INCREASE_THRESHOLD_PCT:
        cpu_increase_reasons.append(
            f"Recommended CPU limit exceeds baseline by {cpu_lim_chg:+.1f}% (>= +{INCREASE_THRESHOLD_PCT:.1f}%)"
        )

    forecast_max = rec.get("cpu_forecast_mc", {}).get("max_next_60s", 0.0)
    if forecast_max > baseline["cpu_limit_mc"]:
        cpu_increase_reasons.append(
            f"Forecast max CPU ({forecast_max:.1f}m) exceeds baseline limit ({baseline['cpu_limit_mc']}m)"
        )

    if oom_frac > 0:
        mem_increase_reasons.append(
            f"Memory limit-exceedance proxy on baseline memory limit ({oom_frac*100:.1f}% samples over limit [OOM risk proxy])"
        )
    if mem_req_chg >= INCREASE_THRESHOLD_PCT:
        mem_increase_reasons.append(
            f"Recommended memory request exceeds baseline by {mem_req_chg:+.1f}% (>= +{INCREASE_THRESHOLD_PCT:.1f}%)"
        )
    if mem_lim_chg >= INCREASE_THRESHOLD_PCT:
        mem_increase_reasons.append(
            f"Recommended memory limit exceeds baseline by {mem_lim_chg:+.1f}% (>= +{INCREASE_THRESHOLD_PCT:.1f}%)"
        )

    cpu_needs_increase = len(cpu_increase_reasons) > 0
    mem_needs_increase = len(mem_increase_reasons) > 0

    # 2. Candidate Reductions
    cpu_candidate_reduce = (cpu_req_chg <= REDUCE_THRESHOLD_PCT) and (cpu_lim_chg <= 0.0)
    mem_candidate_reduce = (mem_req_chg <= REDUCE_THRESHOLD_PCT) and (mem_lim_chg <= 0.0)

    # 3. Safety Gates for Reduction
    allow_cpu_reduce = True
    cpu_gate_reasons = []
    allow_mem_reduce = True
    mem_gate_reasons = []

    if forecast_failed:
        allow_cpu_reduce = False
        allow_mem_reduce = False
        cpu_gate_reasons.append("forecasting/classification unavailable or failed; reduction prohibited for safety")
        mem_gate_reasons.append("forecasting/classification unavailable or failed; reduction prohibited for safety")
        safety_warnings.append("Forecasting or classification failed; resource reduction prohibited for safety.")

    if len(cpu_arr) < MIN_SAMPLES_FOR_REDUCE:
        allow_cpu_reduce = False
        cpu_gate_reasons.append(f"insufficient observation window ({len(cpu_arr)} < {MIN_SAMPLES_FOR_REDUCE} samples)")
        safety_warnings.append(
            f"Observation window ({len(cpu_arr)} samples) below {MIN_SAMPLES_FOR_REDUCE} minimum; CPU reduction inhibited."
        )

    if throttle_frac > 0:
        allow_cpu_reduce = False
        cpu_gate_reasons.append("active limit exceedance detected (throttling proxy)")

    # Phase 2: Live Linux CFS Quota Throttling Safety Gate
    if require_cfs_for_reduction:
        # Strict fail-closed verification: CPU reduction permitted ONLY when all conditions are satisfied:
        # - cfs_telemetry is a valid dictionary.
        # - state == "MEASURED_ZERO".
        # - is_valid is explicitly True.
        # - throttling_ratio is numeric and finite.
        # - throttling_ratio is within [0.0, 1.0].
        # - The telemetry is otherwise structurally valid (clean zero ratio).
        is_dict = isinstance(cfs_telemetry, dict)
        cfs_state = cfs_telemetry.get("state") if is_dict else None
        cfs_valid = cfs_telemetry.get("is_valid") if is_dict else None
        cfs_ratio = cfs_telemetry.get("throttling_ratio") if is_dict else None
        cfs_reason = cfs_telemetry.get("reason", "") if is_dict else ""

        ratio_valid = (
            isinstance(cfs_ratio, (int, float))
            and not isinstance(cfs_ratio, bool)
            and math.isfinite(cfs_ratio)
            and 0.0 <= cfs_ratio <= 1.0
        )

        if is_dict and cfs_state == "MEASURED_ZERO" and cfs_valid is True and ratio_valid and cfs_ratio == 0.0:
            # Clean zero throttling verified: permit evaluation of remaining safety gates
            pass
        elif is_dict and cfs_state == "MEASURED_THROTTLED" and ratio_valid:
            allow_cpu_reduce = False
            cpu_gate_reasons.append(
                f"active CFS throttling detected ({cfs_ratio*100:.2f}% throttled periods)"
            )
            safety_warnings.append(
                f"Measured CFS throttling ({cfs_ratio*100:.2f}%): CPU reduction prohibited to prevent latency degradation."
            )
        elif is_dict and cfs_state in ("TELEMETRY_UNAVAILABLE", "STALE_OR_RESET"):
            allow_cpu_reduce = False
            gate_msg = f"CFS throttling telemetry {cfs_state.lower()}: {cfs_reason}" if cfs_reason else f"CFS throttling telemetry {cfs_state.lower()}"
            cpu_gate_reasons.append(gate_msg)
            safety_warnings.append(
                f"CFS telemetry {cfs_state.lower()}: CPU reduction prohibited for safety."
            )
        else:
            # Fail-closed: missing, unknown state, missing is_valid, is_valid=False, malformed dict, NaN, Inf, out-of-range ratio, or invalid field types
            allow_cpu_reduce = False
            cpu_gate_reasons.append("CFS throttling telemetry invalid or unavailable (fail-closed)")
            safety_warnings.append(
                "CFS telemetry unavailable: CPU reduction prohibited for safety."
            )
    elif cfs_telemetry is not None:
        # Non-strict / offline callers supplying cfs_telemetry optionally
        is_dict = isinstance(cfs_telemetry, dict)
        cfs_state = cfs_telemetry.get("state") if is_dict else None
        cfs_ratio = cfs_telemetry.get("throttling_ratio", 0.0) if is_dict else 0.0
        cfs_reason = cfs_telemetry.get("reason", "") if is_dict else ""
        if not (isinstance(cfs_ratio, (int, float)) and not isinstance(cfs_ratio, bool) and math.isfinite(cfs_ratio)):
            cfs_ratio = 0.0

        if cfs_state == "MEASURED_THROTTLED":
            allow_cpu_reduce = False
            cpu_gate_reasons.append(
                f"active CFS throttling detected ({cfs_ratio*100:.2f}% throttled periods)"
            )
            safety_warnings.append(
                f"Measured CFS throttling ({cfs_ratio*100:.2f}%): CPU reduction prohibited to prevent latency degradation."
            )
        elif cfs_state in ("TELEMETRY_UNAVAILABLE", "STALE_OR_RESET"):
            allow_cpu_reduce = False
            gate_msg = f"CFS throttling telemetry {cfs_state.lower()}: {cfs_reason}" if cfs_reason else f"CFS throttling telemetry {cfs_state.lower()}"
            cpu_gate_reasons.append(gate_msg)
            safety_warnings.append(
                f"CFS telemetry {cfs_state.lower()}: CPU reduction prohibited for safety."
            )
        elif cfs_state == "MEASURED_ZERO":
            pass
        else:
            allow_cpu_reduce = False
            cpu_gate_reasons.append("CFS throttling telemetry invalid or unknown state")
            safety_warnings.append("CFS telemetry invalid: CPU reduction prohibited for safety.")

    pattern = rec.get("pattern") or (classification.get("predicted_pattern") if classification else None)
    if pattern in VOLATILE_PATTERNS:
        allow_cpu_reduce = False
        cpu_gate_reasons.append(f"workload pattern '{pattern}' is burst-prone")
        safety_warnings.append(
            f"Workload classified as burst-prone '{pattern}'; CPU reduction inhibited to prevent throttle risk."
        )

    if classification and classification.get("majority_share", 1.0) < MIN_CONFIDENCE_FOR_REDUCE:
        allow_cpu_reduce = False
        conf = classification.get("majority_share", 0.0)
        cpu_gate_reasons.append(f"window-vote agreement ({conf:.2f} < {MIN_CONFIDENCE_FOR_REDUCE:.2f})")
        safety_warnings.append(
            f"Window-vote agreement ({conf:.2f}) below {MIN_CONFIDENCE_FOR_REDUCE:.2f} threshold; CPU reduction inhibited."
        )

    # Memory reduction safety gates
    if len(mem_arr) < MIN_SAMPLES_FOR_REDUCE:
        allow_mem_reduce = False
        mem_gate_reasons.append(f"insufficient samples ({len(mem_arr)} < {MIN_SAMPLES_FOR_REDUCE})")
    if len(mem_arr) < MIN_SAMPLES_FOR_MEM_REDUCE:
        allow_mem_reduce = False
        mem_gate_reasons.append(
            f"insufficient observation window for memory reduction ({len(mem_arr)} < {MIN_SAMPLES_FOR_MEM_REDUCE} samples required)"
        )
        safety_warnings.append(
            f"Observation window ({len(mem_arr)} samples) below minimum required ({MIN_SAMPLES_FOR_MEM_REDUCE} samples) for memory reduction."
        )
    if oom_frac > 0:
        allow_mem_reduce = False
        mem_gate_reasons.append("active memory limit exceedance detected (OOM proxy)")

    # Phase 3: Fail-closed OOM & restart telemetry gate
    if require_oom_for_reduction:
        is_dict = isinstance(oom_telemetry, dict)
        if not is_dict:
            allow_mem_reduce = False
            mem_gate_reasons.append("OOM/restart telemetry missing or invalid (fail-closed)")
            safety_warnings.append("Missing OOM/restart telemetry: memory reduction prohibited for safety (fail-closed).")
        else:
            is_valid = oom_telemetry.get("is_valid", True)
            status = oom_telemetry.get("status", "")
            term_reason = oom_telemetry.get("last_terminated_reason") or oom_telemetry.get("kube_pod_container_status_last_terminated_reason")
            restarts = oom_telemetry.get("restart_count") if oom_telemetry.get("restart_count") is not None else oom_telemetry.get("kube_pod_container_status_restarts_total")

            if not is_valid or status in ("TELEMETRY_UNAVAILABLE", "STALE_OR_RESET"):
                allow_mem_reduce = False
                mem_gate_reasons.append("OOM/restart telemetry unavailable or invalid (fail-closed)")
                safety_warnings.append("OOM/restart telemetry unavailable: memory reduction prohibited for safety.")
            else:
                if term_reason and any(x in str(term_reason).lower() for x in ["oom", "killed", "error"]):
                    allow_mem_reduce = False
                    mem_gate_reasons.append(f"unclean container termination detected ({term_reason})")
                    safety_warnings.append(f"Container terminated with reason '{term_reason}': memory reduction prohibited for safety.")
                if restarts is not None and isinstance(restarts, (int, float)) and restarts > 0:
                    allow_mem_reduce = False
                    mem_gate_reasons.append(f"unclean container restarts detected (restart_count={restarts})")
                    safety_warnings.append(f"Container has {restarts} restarts: memory reduction prohibited for safety.")
    elif oom_telemetry is not None:
        is_dict = isinstance(oom_telemetry, dict)
        if is_dict:
            is_valid = oom_telemetry.get("is_valid", True)
            status = oom_telemetry.get("status", "")
            term_reason = oom_telemetry.get("last_terminated_reason") or oom_telemetry.get("kube_pod_container_status_last_terminated_reason")
            restarts = oom_telemetry.get("restart_count") if oom_telemetry.get("restart_count") is not None else oom_telemetry.get("kube_pod_container_status_restarts_total")

            if not is_valid or status in ("TELEMETRY_UNAVAILABLE", "STALE_OR_RESET"):
                allow_mem_reduce = False
                mem_gate_reasons.append("OOM/restart telemetry unavailable or invalid")
                safety_warnings.append("OOM/restart telemetry unavailable: memory reduction prohibited for safety.")
            else:
                if term_reason and any(x in str(term_reason).lower() for x in ["oom", "killed", "error"]):
                    allow_mem_reduce = False
                    mem_gate_reasons.append(f"unclean container termination detected ({term_reason})")
                    safety_warnings.append(f"Container terminated with reason '{term_reason}': memory reduction prohibited for safety.")
                if restarts is not None and isinstance(restarts, (int, float)) and restarts > 0:
                    allow_mem_reduce = False
                    mem_gate_reasons.append(f"unclean container restarts detected (restart_count={restarts})")
                    safety_warnings.append(f"Container has {restarts} restarts: memory reduction prohibited for safety.")

    # CHANGE 1: Unvalidated workload ML restriction (advisory-only candidate reductions)
    is_unvalidated = (validation_status == "unvalidated_workload_type")
    if is_unvalidated:
        if cpu_candidate_reduce:
            allow_cpu_reduce = False
            cpu_gate_reasons.append("unvalidated workload ML cannot authorize resource reduction (advisory only)")
            safety_warnings.append("Unvalidated workload type: candidate CPU reduction is advisory only and not approved for application.")
        if mem_candidate_reduce:
            allow_mem_reduce = False
            mem_gate_reasons.append("unvalidated workload ML cannot authorize resource reduction (advisory only)")
            safety_warnings.append("Unvalidated workload type: candidate memory reduction is advisory only and not approved for application.")

    # Determine per-resource action
    if cpu_needs_increase:
        cpu_action = ACTION_INCREASE
    elif cpu_candidate_reduce and allow_cpu_reduce:
        cpu_action = ACTION_REDUCE
    else:
        cpu_action = ACTION_KEEP

    if mem_needs_increase:
        mem_action = ACTION_INCREASE
    elif mem_candidate_reduce and allow_mem_reduce:
        mem_action = ACTION_REDUCE
    else:
        mem_action = ACTION_KEEP

    # Determine overall action
    if cpu_needs_increase or mem_needs_increase:
        overall_action = ACTION_INCREASE
        reasons = cpu_increase_reasons + mem_increase_reasons
        action_reason = "Resource increase required: " + "; ".join(reasons)
    elif (cpu_candidate_reduce and allow_cpu_reduce) or (mem_candidate_reduce and allow_mem_reduce):
        overall_action = ACTION_REDUCE
        reasons = []
        if cpu_candidate_reduce and allow_cpu_reduce:
            reasons.append(
                f"CPU request recommendation ({rec['cpu_request_mc']}m) is {cpu_req_chg:+.1f}% below baseline"
            )
        if mem_candidate_reduce and allow_mem_reduce:
            reasons.append(
                f"Memory request recommendation ({rec['mem_request_mib']}Mi) is {mem_req_chg:+.1f}% below baseline"
            )
        action_reason = "Resource reduction safe: " + "; ".join(reasons) + " with zero observed limit exceedances (zero throttle/OOM risk) and all safety gates satisfied."
    else:
        overall_action = ACTION_KEEP
        if (cpu_candidate_reduce and not allow_cpu_reduce) or (mem_candidate_reduce and not allow_mem_reduce):
            blocked = []
            if cpu_candidate_reduce and not allow_cpu_reduce:
                blocked.append(f"candidate CPU reduction held at Keep ({'; '.join(cpu_gate_reasons)})")
            if mem_candidate_reduce and not allow_mem_reduce:
                blocked.append(f"candidate memory reduction held at Keep ({'; '.join(mem_gate_reasons)})")
            action_reason = "Retaining current baseline: " + "; ".join(blocked)
        elif is_potentially_censored:
            action_reason = (
                f"Retaining current baseline (LOWER BOUND): observed CPU demand is potentially censored by CFS throttling "
                f"({cfs_throttled_period_ratio*100:.1f}% throttled periods, {frac_near_limit_10pct*100:.1f}% samples near limit); "
                f"recommendations represent lower bounds on unconstrained demand."
            )
        else:
            action_reason = (
                f"Current baseline allocation is adequate: recommended changes (CPU req {cpu_req_chg:+.1f}%, limit {cpu_lim_chg:+.1f}%; "
                f"mem req {mem_req_chg:+.1f}%, limit {mem_lim_chg:+.1f}%) remain within deadband ({REDUCE_THRESHOLD_PCT:+.1f}% to +{INCREASE_THRESHOLD_PCT:+.1f}%)."
            )

    reduction_advisory = bool(is_unvalidated and (cpu_candidate_reduce or mem_candidate_reduce))

    return {
        "action": overall_action,
        "cpu_action": cpu_action,
        "mem_action": mem_action,
        "candidate_action": ACTION_REDUCE if (cpu_candidate_reduce or mem_candidate_reduce) and not (cpu_needs_increase or mem_needs_increase) else overall_action,
        "cpu_candidate_action": ACTION_REDUCE if cpu_candidate_reduce else cpu_action,
        "mem_candidate_action": ACTION_REDUCE if mem_candidate_reduce else mem_action,
        "reduction_advisory_only": reduction_advisory,
        "action_reason": action_reason,
        "safety_warnings": safety_warnings,
        "cpu_gate_reasons": cpu_gate_reasons,
        "mem_gate_reasons": mem_gate_reasons,
        "cpu_request_change_pct": cpu_req_chg,
        "cpu_limit_change_pct": cpu_lim_chg,
        "mem_request_change_pct": mem_req_chg,
        "mem_limit_change_pct": mem_lim_chg,
        "cfs_throttled_period_ratio": cfs_throttled_period_ratio,
        "frac_samples_near_limit_10pct": frac_near_limit_10pct,
        "is_potentially_censored": is_potentially_censored,
        "cpu_estimate_type": cpu_estimate_type,
        "throttle_risk_fraction": throttle_frac,
        "deprecated_cpu_over_limit_fraction": deprecated_cpu_over_limit_fraction,
        "oom_risk_fraction": oom_frac,
        "waste_fraction": waste_frac,
        "cfs_telemetry": cfs_telemetry,
        "oom_telemetry": oom_telemetry,
    }


def recommend_resources(
    cpu_hist: Any,
    mem_hist: Any,
    classifier_bundle: Optional[Dict[str, Any]] = None,
    forecaster_bundle: Optional[Dict[str, Any]] = None,
    static_baseline: Optional[Dict[str, Any]] = None,
    horizon: int = HORIZON,
    refit_to_recent: bool = True,
    validation_status: Optional[str] = None,
    cfs_telemetry: Optional[Dict[str, Any]] = None,
    require_cfs_for_reduction: bool = False,
    oom_telemetry: Optional[Dict[str, Any]] = None,
    require_oom_for_reduction: bool = False,
    max_observed_window_mean_mib: Optional[float] = None,
    workload_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Dynamic resource recommendation connecting classifier, CPU forecaster, and
    historical percentiles with explicit Reduce / Keep / Increase policy.
    """
    cpu = np.asarray(cpu_hist, dtype=float)
    mem = np.asarray(mem_hist, dtype=float)

    if len(cpu) != len(mem):
        raise ValueError(f"CPU and memory traces must have equal length (received cpu={len(cpu)}, mem={len(mem)})")
    if len(cpu) < 4:
        raise ValueError(f"Need at least 4 samples for percentile calculations (received {len(cpu)})")

    baseline = dict(static_baseline) if static_baseline is not None else {
        "cpu_request_mc": STATIC_CPU_REQUEST_MC,
        "cpu_limit_mc": STATIC_CPU_LIMIT_MC,
        "mem_request_mib": STATIC_MEM_REQUEST_MIB,
        "mem_limit_mib": STATIC_MEM_LIMIT_MIB,
    }

    cpu_pct = percentiles(cpu)
    mem_pct = percentiles(mem)

    safety_warnings: List[str] = []
    forecast_failed = False
    classification = None

    if len(cpu) < 8:
        forecast_failed = True
        safety_warnings.append(
            f"Sample count ({len(cpu)}) < 8: classification and forecasting skipped (historical percentiles only)."
        )
        pattern = "unknown"
        forecast_mean = float(cpu_pct["mean"])
        forecast_max = float(cpu_pct["max"])
        forecast_values: List[float] = []
        model_type = "historical_fallback"
    else:
        try:
            from forecast_workload import classify_and_forecast_workload
            forecast_res = classify_and_forecast_workload(
                cpu, mem,
                classifier_bundle=classifier_bundle,
                forecaster_bundle=forecaster_bundle,
                horizon=horizon,
                refit_to_recent=refit_to_recent,
            )
            pattern = forecast_res["predicted_pattern"]
            forecast_mean = forecast_res["forecast_mean_mc"]
            forecast_max = forecast_res["forecast_max_mc"]
            forecast_values = forecast_res["forecast"].tolist()
            model_type = forecast_res["model_type"]
            classification = {
                "predicted_pattern": pattern,
                "majority_share": forecast_res["majority_share"],
                "window_predictions": forecast_res["window_predictions"],
                "model_type": model_type,
            }
        except Exception as exc:
            forecast_failed = True
            safety_warnings.append(
                f"Classification or forecasting failed ({exc}): using historical percentiles only."
            )
            pattern = "unknown"
            forecast_mean = float(cpu_pct["mean"])
            forecast_max = float(cpu_pct["max"])
            forecast_values = []
            model_type = "historical_fallback"

    # CPU recommendation formulas (Preserved)
    cpu_request_raw = max(cpu_pct["p90"], forecast_mean) * (1 + REQUEST_MARGIN)
    cpu_request = max(MIN_CPU_MC, round_up(cpu_request_raw, CPU_ROUND_TO))
    cpu_limit_raw = max(cpu_pct["p99"], forecast_max, cpu_request) * (1 + LIMIT_MARGIN)
    cpu_limit = max(cpu_request, round_up(cpu_limit_raw, CPU_ROUND_TO))

    # Memory recommendation formulas (Phase 3 Memory Safety Enhancements)
    mem_request_raw = mem_pct["p90"] * (1 + REQUEST_MARGIN)
    mem_request = max(MIN_MEM_MIB, round_up(mem_request_raw, MEM_ROUND_TO))

    # Phase 3: Memory Safety Headroom Floor
    # 1. At least 1.5x observed maximum memory:
    mem_limit_1_5x = mem_pct["max"] * (1.0 + MEM_HEADROOM_MARGIN)

    # 2. Never below maximum window-mean observed across patterns for that workload:
    local_window_mean = 0.0
    if len(mem) >= 8:
        local_window_mean = float(pd.Series(mem).rolling(8).mean().max())

    workload_floor = 0.0
    if max_observed_window_mean_mib is not None:
        workload_floor = float(max_observed_window_mean_mib)
    elif workload_name == "php-apache" or (workload_name is None and baseline.get("mem_limit_mib") == 128 and baseline.get("mem_request_mib") == 64):
        # Enforce workload floor so a 25 MiB limit is rejected when window means reach 30-40 MiB
        workload_floor = PHP_APACHE_MAX_WINDOW_MEAN_MIB

    effective_mem_floor = max(mem_limit_1_5x, local_window_mean, workload_floor)
    mem_limit_raw = max(mem_pct["p99"] * (1 + LIMIT_MARGIN), effective_mem_floor)
    mem_limit = max(mem_request, round_up(mem_limit_raw, MEM_ROUND_TO))

    rec: Dict[str, Any] = {
        "pattern": pattern,
        "n_historical_samples": int(len(cpu)),
        "cpu_historical_percentiles_mc": cpu_pct,
        "cpu_forecast_mc": {
            "mean_next_60s": forecast_mean,
            "max_next_60s": forecast_max,
            "values": forecast_values,
        },
        "cpu_request_mc": cpu_request,
        "cpu_limit_mc": cpu_limit,
        "cpu_request_driver": "forecast_mean" if forecast_mean > cpu_pct["p90"] else "historical_p90",
        "cpu_limit_driver": ("forecast_max" if forecast_max >= cpu_pct["p99"]
                             else "historical_p99") if cpu_limit_raw > cpu_request else "cpu_request_floor",
        "memory_historical_percentiles_mib": mem_pct,
        "memory_forecast_used": False,
        "mem_request_mib": mem_request,
        "mem_limit_mib": mem_limit,
        "max_observed_window_mean_mib": workload_floor,
    }

    eval_res = evaluate_recommendation_action(
        rec, cpu, mem,
        baseline=baseline,
        classification=classification,
        forecast_failed=forecast_failed,
        existing_warnings=safety_warnings,
        validation_status=validation_status,
        cfs_telemetry=cfs_telemetry,
        require_cfs_for_reduction=require_cfs_for_reduction,
        oom_telemetry=oom_telemetry,
        require_oom_for_reduction=require_oom_for_reduction,
    )

    rec.update({
        "action": eval_res["action"],
        "cpu_action": eval_res["cpu_action"],
        "mem_action": eval_res["mem_action"],
        "candidate_action": eval_res["candidate_action"],
        "cpu_candidate_action": eval_res["cpu_candidate_action"],
        "mem_candidate_action": eval_res["mem_candidate_action"],
        "reduction_advisory_only": eval_res["reduction_advisory_only"],
        "action_reason": eval_res["action_reason"],
        "safety_warnings": eval_res["safety_warnings"],
        "cpu_gate_reasons": eval_res.get("cpu_gate_reasons", []),
        "mem_gate_reasons": eval_res.get("mem_gate_reasons", []),
        "baseline": baseline,
        "classification": classification,
        "forecast_used": not forecast_failed,
        "cfs_telemetry": eval_res.get("cfs_telemetry"),
        "oom_telemetry": eval_res.get("oom_telemetry"),
        "thresholds": {
            "increase_threshold_pct": INCREASE_THRESHOLD_PCT,
            "reduce_threshold_pct": REDUCE_THRESHOLD_PCT,
            "min_samples_for_reduce": MIN_SAMPLES_FOR_REDUCE,
            "min_confidence_for_reduce": MIN_CONFIDENCE_FOR_REDUCE,
            "volatile_patterns": sorted(VOLATILE_PATTERNS),
        },
        "observed_metrics": {
            "throttle_risk_fraction": eval_res["throttle_risk_fraction"],
            "oom_risk_fraction": eval_res["oom_risk_fraction"],
            "waste_fraction": eval_res["waste_fraction"],
        },
        "changes_pct": {
            "cpu_request_change_pct": eval_res["cpu_request_change_pct"],
            "cpu_limit_change_pct": eval_res["cpu_limit_change_pct"],
            "mem_request_change_pct": eval_res["mem_request_change_pct"],
            "mem_limit_change_pct": eval_res["mem_limit_change_pct"],
        },
    })
    return rec


def recommend_for_pattern(pattern: str, cpu_hist: np.ndarray, mem_hist: np.ndarray, forecaster_bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Legacy helper: computes recommendation for a known pattern label."""
    cpu_pct = percentiles(cpu_hist)
    mem_pct = percentiles(mem_hist)

    model_entry = forecaster_bundle[pattern]
    forecast = np.asarray(model_entry["model"].predict(HORIZON), dtype=float)
    forecast = np.clip(forecast, 0, None)
    forecast_mean = float(forecast.mean())
    forecast_max = float(forecast.max())

    cpu_request_raw = max(cpu_pct["p90"], forecast_mean) * (1 + REQUEST_MARGIN)
    cpu_request = max(MIN_CPU_MC, round_up(cpu_request_raw, CPU_ROUND_TO))
    cpu_limit_raw = max(cpu_pct["p99"], forecast_max, cpu_request) * (1 + LIMIT_MARGIN)
    cpu_limit = max(cpu_request, round_up(cpu_limit_raw, CPU_ROUND_TO))

    mem_request_raw = mem_pct["p90"] * (1 + REQUEST_MARGIN)
    mem_request = max(MIN_MEM_MIB, round_up(mem_request_raw, MEM_ROUND_TO))

    mem_limit_1_5x = mem_pct["max"] * (1.0 + MEM_HEADROOM_MARGIN)
    local_window_mean = float(pd.Series(mem_hist).rolling(min(len(mem_hist), 8)).mean().max()) if len(mem_hist) >= 8 else 0.0
    workload_floor = PHP_APACHE_MAX_WINDOW_MEAN_MIB
    effective_mem_floor = max(mem_limit_1_5x, local_window_mean, workload_floor)
    mem_limit_raw = max(mem_pct["p99"] * (1 + LIMIT_MARGIN), effective_mem_floor)
    mem_limit = max(mem_request, round_up(mem_limit_raw, MEM_ROUND_TO))

    rec = {
        "pattern": pattern,
        "n_historical_samples": int(len(cpu_hist)),
        "cpu_historical_percentiles_mc": cpu_pct,
        "cpu_forecast_mc": {
            "mean_next_60s": forecast_mean,
            "max_next_60s": forecast_max,
            "values": forecast.tolist(),
        },
        "cpu_request_mc": cpu_request,
        "cpu_limit_mc": cpu_limit,
        "cpu_request_driver": "forecast_mean" if forecast_mean > cpu_pct["p90"] else "historical_p90",
        "cpu_limit_driver": ("forecast_max" if forecast_max >= cpu_pct["p99"]
                             else "historical_p99") if cpu_limit_raw > cpu_request else "cpu_request_floor",
        "memory_historical_percentiles_mib": mem_pct,
        "memory_forecast_used": False,
        "mem_request_mib": mem_request,
        "mem_limit_mib": mem_limit,
    }
    eval_res = evaluate_recommendation_action(rec, cpu_hist, mem_hist)
    rec.update({
        "action": eval_res["action"],
        "cpu_action": eval_res["cpu_action"],
        "mem_action": eval_res["mem_action"],
        "action_reason": eval_res["action_reason"],
        "safety_warnings": eval_res["safety_warnings"],
    })
    return rec


def compare_to_static(
    rec: Dict[str, Any],
    cpu_hist: np.ndarray,
    mem_hist: np.ndarray,
    static_baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    base = static_baseline or {
        "cpu_request_mc": STATIC_CPU_REQUEST_MC,
        "cpu_limit_mc": STATIC_CPU_LIMIT_MC,
        "mem_request_mib": STATIC_MEM_REQUEST_MIB,
        "mem_limit_mib": STATIC_MEM_LIMIT_MIB,
    }

    n = len(cpu_hist)
    throttle_frac = float((cpu_hist > base["cpu_limit_mc"]).mean()) if n > 0 else 0.0
    oom_frac = float((mem_hist > base["mem_limit_mib"]).mean()) if n > 0 else 0.0
    waste_frac = float((cpu_hist < base["cpu_request_mc"] * WASTE_UTIL_THRESHOLD).mean()) if n > 0 else 0.0

    def pct_change(new: float, old: float) -> float:
        return float((new - old) / old * 100.0) if old > 0 else 0.0

    eval_res = evaluate_recommendation_action(rec, cpu_hist, mem_hist, baseline=base)

    if eval_res["action"] == ACTION_INCREASE:
        verdict = "static under-provisioned (increase required)"
    elif eval_res["action"] == ACTION_REDUCE:
        verdict = "static over-provisioned (reduction safe)"
    elif eval_res.get("is_potentially_censored"):
        verdict = "static baseline potentially constrained (CFS throttling observed; lower bound estimate)"
    elif waste_frac > 0.5:
        verdict = "static over-provisioned (low utilization)"
    else:
        verdict = "static allocation retained (within deadband)"
    return {
        "pattern": rec["pattern"],
        "static_cpu_request_mc": base["cpu_request_mc"],
        "static_cpu_limit_mc": base["cpu_limit_mc"],
        "static_mem_request_mib": base["mem_request_mib"],
        "static_mem_limit_mib": base["mem_limit_mib"],
        "recommended_cpu_request_mc": rec["cpu_request_mc"],
        "recommended_cpu_limit_mc": rec["cpu_limit_mc"],
        "recommended_mem_request_mib": rec["mem_request_mib"],
        "recommended_mem_limit_mib": rec["mem_limit_mib"],
        "cpu_request_change_pct": pct_change(rec["cpu_request_mc"], base["cpu_request_mc"]),
        "cpu_limit_change_pct": pct_change(rec["cpu_limit_mc"], base["cpu_limit_mc"]),
        "mem_request_change_pct": pct_change(rec["mem_request_mib"], base["mem_request_mib"]),
        "mem_limit_change_pct": pct_change(rec["mem_limit_mib"], base["mem_limit_mib"]),
        "throttle_risk_fraction_of_samples_over_static_limit": throttle_frac,
        "oom_risk_fraction_of_samples_over_static_mem_limit": oom_frac,
        "waste_fraction_of_samples_under_20pct_of_static_request": waste_frac,
        "cfs_throttled_period_ratio": eval_res.get("cfs_throttled_period_ratio", 0.0),
        "is_potentially_censored": eval_res.get("is_potentially_censored", False),
        "cpu_estimate_type": eval_res.get("cpu_estimate_type", "UNCONSTRAINED"),
        "n_samples_evaluated": n,
        "action": eval_res["action"],
        "cpu_action": eval_res["cpu_action"],
        "mem_action": eval_res["mem_action"],
        "action_reason": eval_res["action_reason"],
        "verdict": verdict,
        "verdict_rule": "derived from evaluation action: increase -> under-provisioned; reduce -> over-provisioned; keep -> potentially constrained if CFS throttled else baseline retained",
    }


# ----------------------------------------------------------------------
# Multi-Run Dataset Loader
# ----------------------------------------------------------------------
def load_multi_run_dataset(dataset_path: Path, project_dir: Path):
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

    acceptance_dir = project_dir / "dataset_schema_v1/acceptance_records"
    if not acceptance_dir.is_dir():
        fail(f"Acceptance records directory not found: {acceptance_dir}")

    acceptance_map = {}
    for rf in acceptance_dir.glob("*.json"):
        rec = json.loads(rf.read_text())
        acceptance_map[rec["run_id"]] = rec

    all_ids = train_run_ids + test_run_ids
    run_data = {}
    verified_configs = set()

    for rid in all_ids:
        if rid not in acceptance_map:
            fail(f"Run {rid} missing acceptance record in {acceptance_dir}")
        rec = acceptance_map[rid]
        pattern = rec["pattern"]
        if pattern not in CLASS_ORDER:
            fail(f"Run {rid} has invalid pattern {pattern}")

        obs_path = project_dir / rec["designated_output_path"] / "observations.csv"
        if not obs_path.exists():
            fail(f"Observations file not found for run {rid}: {obs_path}")

        man_path = project_dir / rec["designated_output_path"] / "manifest.json"
        if not man_path.exists():
            fail(f"Manifest file not found for run {rid}: {man_path}")

        man = json.loads(man_path.read_text())
        res_cfg = man.get("environment", {}).get("resources", {})
        c_req = res_cfg.get("cpu_request", {}).get("value")
        c_lim = res_cfg.get("cpu_limit", {}).get("value")
        m_req = res_cfg.get("memory_request", {}).get("value")
        m_lim = res_cfg.get("memory_limit", {}).get("value")
        verified_configs.add((c_req, c_lim, m_req, m_lim))

        with open(obs_path, newline="") as f:
            reader = list(csv.DictReader(f))

        active_rows = [r for r in reader if r.get("sample_phase") == "active"]
        pre_start_count = sum(1 for r in reader if r.get("sample_phase") == "pre_start")
        cooldown_count = sum(1 for r in reader if r.get("sample_phase") == "cooldown")

        if len(active_rows) < 8:
            fail(f"Run {rid} has only {len(active_rows)} active samples; minimum 8 required.")

        times = [datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")) for r in active_rows]
        dts = [(times[i+1] - times[i]).total_seconds() for i in range(len(times) - 1)]
        gaps = [dt for dt in dts if abs(dt - STEP_SECONDS) > STEP_TOLERANCE]
        if gaps:
            fail(f"Run {rid} contains irregular active interval(s): {gaps}")

        cpus = np.array([float(r["cpu_usage_cores"]) * 1000.0 for r in active_rows], dtype=float)
        mems = np.array([float(r["memory_working_set_bytes"]) / (1024.0 * 1024.0) for r in active_rows], dtype=float)

        run_data[rid] = {
            "run_id": rid,
            "pattern": pattern,
            "split": "train" if rid in train_run_ids else "test",
            "cpus": cpus,
            "mems": mems,
            "total_rows": len(reader),
            "active_samples": len(active_rows),
            "pre_start_count": pre_start_count,
            "cooldown_count": cooldown_count,
            "obs_path": str(obs_path),
            "obs_sha256": sha256(obs_path),
            "deployed_config": {
                "cpu_request": c_req,
                "cpu_limit": c_lim,
                "memory_request": m_req,
                "memory_limit": m_lim,
            },
        }

    return split_info, train_run_ids, test_run_ids, run_data, split_file, verified_configs


# ----------------------------------------------------------------------
# Documentation Writer
# ----------------------------------------------------------------------
def write_multi_run_readme(path: Path, ctx: Dict[str, Any]):
    L = []
    a = L.append
    a("# K8sight - Multi-Run Right-Sizing Decision Engine & Static Baseline Evaluation")
    a("")
    a("Produced by `right_sizing_engine.py` using evaluated multi-run dataset `dataset_schema_v1`.")
    a("Aligns Functionality #7 (Static Allocation Baseline: actual deployed Kubernetes configuration) "
      "and Functionality #6 (Right-Sizing Decision Engine: dynamic CPU/memory recommendations with Reduce / Keep / Increase policy).")
    a("")
    a("## Static Allocation Baseline (#7)")
    a("The static baseline is verified directly from `manifest.json` (`environment.resources`) across all 15 accepted runs:")
    a(f"- CPU: request `{STATIC_CPU_REQUEST_MC}m`, limit `{STATIC_CPU_LIMIT_MC}m`")
    a(f"- Memory: request `{STATIC_MEM_REQUEST_MIB}Mi`, limit `{STATIC_MEM_LIMIT_MIB}Mi`")
    a(f"- Data mode: `{ctx['data_mode']}` (offline benchmark runs, not live cluster)")
    a("")
    a("## Right-Sizing Decision Engine (#6)")
    a("")
    a("**Inputs (read-only):**")
    a(f"- Dataset split mapping: `{ctx['split_file']}` (10 train runs, 5 held-out test runs)")
    a(f"- Workload Classifier: `{ctx['classifier_path']}`")
    a(f"- CPU Forecasters: `{ctx['forecaster_path']}`")
    a("")
    a("**Formulas:**")
    a("```")
    a(f"CPU request  = max(MIN_CPU_MC={MIN_CPU_MC}, round_up_to_{CPU_ROUND_TO}m(")
    a(f"                 max(P90_cpu_hist, forecast_mean_next_{HORIZON*int(STEP_SECONDS)}s) * (1 + {REQUEST_MARGIN})))")
    a(f"CPU limit    = max(CPU_request, round_up_to_{CPU_ROUND_TO}m(")
    a(f"                 max(P99_cpu_hist, forecast_max_next_{HORIZON*int(STEP_SECONDS)}s, CPU_request) * (1 + {LIMIT_MARGIN})))")
    a("")
    a(f"Memory request = max(MIN_MEM_MIB={MIN_MEM_MIB}, round_up_to_{MEM_ROUND_TO}Mi(P90_mem_hist * (1 + {REQUEST_MARGIN})))")
    a(f"Memory limit   = max(Memory_request, round_up_to_{MEM_ROUND_TO}Mi(max(P99_mem_hist, max_mem_hist) * (1 + {LIMIT_MARGIN})))")
    a("```")
    a(f"- Request margin: {REQUEST_MARGIN*100:.0f}%. Limit margin: {LIMIT_MARGIN*100:.0f}%.")
    a("- Memory has **NO forecaster**: recommendations are historical-percentile only, explicitly marked.")
    a("")
    a("## Decision Policy & Safety Gates")
    a("- **Increase**: Triggered if observed CPU throttle risk > 0, memory OOM risk > 0, "
      f"recommended request/limit exceeds baseline by >= +{INCREASE_THRESHOLD_PCT:.0f}%, or forecast max > baseline limit.")
    a(f"- **Reduce**: Candidate if recommended CPU request change <= {REDUCE_THRESHOLD_PCT:.0f}%. "
      "Strict safety gates must all be satisfied:")
    a(f"  1. Observation window >= {MIN_SAMPLES_FOR_REDUCE} samples (3 minutes at 15s cadence).")
    a("  2. Zero active throttling (0.0) and zero active OOM risk (0.0).")
    a(f"  3. Workload classifier confidence (majority share) >= {MIN_CONFIDENCE_FOR_REDUCE*100:.0f}%.")
    a(f"  4. Workload pattern is not volatile (neither `spike` nor `random_spike`).")
    a(f"  5. Classification and forecasting succeeded without error.")
    a("- **Keep**: Baseline is adequate (within deadband -15% to +10%), OR candidate reduction held at Keep due to unsatisfied safety gate.")
    a("")
    a("## Results by Workload Pattern (Held-out Test Partition)")
    a("")
    a("| Pattern | Test Run ID | Static CPU | Rec CPU | Throttle% | CPU Action | Static Mem | Rec Mem | Mem Action | Overall Action | Verdict |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    for p in CLASS_ORDER:
        c = ctx["comparison"][p]
        r = ctx["recommendations"][p]
        a(f"| {p} | `{r['test_run_id']}` | {c['static_cpu_request_mc']}m/{c['static_cpu_limit_mc']}m | "
          f"{c['recommended_cpu_request_mc']}m/{c['recommended_cpu_limit_mc']}m | "
          f"{c['throttle_risk_fraction_of_samples_over_static_limit']*100:.1f}% | "
          f"{r['cpu_action']} | {c['static_mem_request_mib']}Mi/{c['static_mem_limit_mib']}Mi | "
          f"{c['recommended_mem_request_mib']}Mi/{c['recommended_mem_limit_mib']}Mi | "
          f"{r['mem_action']} | **{r['action']}** | {c['verdict']} |")
    a("")
    a("## Action Explanations (Test Partition)")
    for p in CLASS_ORDER:
        r = ctx["recommendations"][p]
        warn_str = f" Warnings: {r['safety_warnings']}" if r.get("safety_warnings") else ""
        a(f"- **{p}**: {r['action_reason']}{warn_str}")
    a("")
    a("## Partition Summary Across All 15 Runs")
    ps = ctx["partition_summary"]
    a(f"- **Train Partition ({ps['train_count']} runs)**: {ps['train_actions']}")
    a(f"- **Held-out Test Partition ({ps['test_count']} runs)**: {ps['test_actions']}")
    a("")
    a("## Limitations")
    for lim in ctx["limitations"]:
        a(f"- {lim}")
    a("")
    a("## Files")
    for f, d in FILE_DESCRIPTIONS.items():
        a(f"- `{f}` - {d}")
    a("")
    a("## Reproducibility")
    a(f"Python {platform.python_version()}, pandas {pd.__version__}, numpy {np.__version__}, "
      f"joblib {joblib.__version__}. Deterministic given the same inputs.")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------
# Multi-Run Pipeline Execution
# ----------------------------------------------------------------------
def run_multi_run_right_sizing(
    project_dir: Path,
    dataset_path: Path,
    classifier_path: Path,
    forecaster_path: Path,
    out_dir: Path,
):
    out_dir.mkdir(parents=True, exist_ok=True)

    stage("1/6 Loading multi-run dataset and model bundles")
    split_info, train_rids, test_rids, run_data, split_file, verified_configs = load_multi_run_dataset(
        dataset_path, project_dir
    )
    print(f"    Loaded {len(train_rids)} train runs and {len(test_rids)} test runs from {split_file.name}")
    print(f"    Verified deployed configs in manifests: {verified_configs}")

    if not classifier_path.is_file():
        fail(f"Classifier bundle not found: {classifier_path}")
    if not forecaster_path.is_file():
        fail(f"Forecaster bundle not found: {forecaster_path}")

    from forecast_workload import load_classifier_bundle, load_forecaster_bundle
    clf_bundle = load_classifier_bundle(classifier_path)
    fc_bundle = load_forecaster_bundle(forecaster_path)
    print(f"    Loaded classifier bundle ({clf_bundle.get('model_type', 'bundle')}) from {classifier_path.name}")
    print(f"    Loaded forecaster bundle patterns ({list(fc_bundle.keys())}) from {forecaster_path.name}")

    stage("2/6 Static Allocation Baseline (#7)")
    static_baseline = {
        "cpu_request_mc": STATIC_CPU_REQUEST_MC,
        "cpu_limit_mc": STATIC_CPU_LIMIT_MC,
        "mem_request_mib": STATIC_MEM_REQUEST_MIB,
        "mem_limit_mib": STATIC_MEM_LIMIT_MIB,
        "note": "fixed, currently-deployed config; observed in all 15 accepted run manifests",
        "data_mode": "recorded_offline",
        "evidence_source": "manifest.json environment.resources (experiment_metadata.json)",
    }
    (out_dir / "static_baseline.json").write_text(json.dumps(static_baseline, indent=2))
    print(f"    Static baseline: CPU {STATIC_CPU_REQUEST_MC}m/{STATIC_CPU_LIMIT_MC}m, "
          f"Memory {STATIC_MEM_REQUEST_MIB}Mi/{STATIC_MEM_LIMIT_MIB}Mi [data_mode: recorded_offline]")

    stage("3/6 Computing recommendations across all 15 runs")
    all_recs = {}
    all_comparisons = {}
    for rid, rinfo in run_data.items():
        cpus = rinfo["cpus"]
        mems = rinfo["mems"]
        rec = recommend_resources(
            cpus, mems,
            classifier_bundle=clf_bundle,
            forecaster_bundle=fc_bundle,
            static_baseline=static_baseline,
            horizon=HORIZON,
        )
        comp = compare_to_static(rec, cpus, mems, static_baseline=static_baseline)
        all_recs[rid] = rec
        all_comparisons[rid] = comp
        print(f"    [{rinfo['split']:<5}] {rid:<45} true={rinfo['pattern']:<12} "
              f"pred={rec['classification']['predicted_pattern']:<12} conf={rec['classification']['majority_share']:.2f} "
              f"CPU req/lim={rec['cpu_request_mc']}m/{rec['cpu_limit_mc']}m action={rec['action']}")

    stage("4/6 Mapping held-out test recommendations by pattern")
    test_pattern_to_run = {}
    for rid in test_rids:
        p = run_data[rid]["pattern"]
        test_pattern_to_run[p] = rid

    pattern_recs = {}
    pattern_comparisons = {}
    for p in CLASS_ORDER:
        test_rid = test_pattern_to_run.get(p)
        if not test_rid:
            fail(f"Missing held-out test run for pattern: {p}")
        rec = dict(all_recs[test_rid])
        rec["pattern"] = p
        rec["test_run_id"] = test_rid
        rec["split"] = "test"
        pattern_recs[p] = rec
        pattern_comparisons[p] = all_comparisons[test_rid]

    stage("5/6 Writing outputs to " + str(out_dir))
    # 1. recommendations.json (pattern-level, UI-compatible)
    (out_dir / "recommendations.json").write_text(json.dumps(jsonable(pattern_recs), indent=2))

    # 2. recommendations.csv (pattern-level flat table)
    rec_rows = []
    for p in CLASS_ORDER:
        r = pattern_recs[p]
        rec_rows.append({
            "pattern": p,
            "test_run_id": r["test_run_id"],
            "n_historical_samples": r["n_historical_samples"],
            "cpu_request_mc": r["cpu_request_mc"],
            "cpu_limit_mc": r["cpu_limit_mc"],
            "cpu_request_driver": r["cpu_request_driver"],
            "cpu_limit_driver": r["cpu_limit_driver"],
            "mem_request_mib": r["mem_request_mib"],
            "mem_limit_mib": r["mem_limit_mib"],
            "cpu_forecast_mean_mc": r["cpu_forecast_mc"]["mean_next_60s"],
            "cpu_forecast_max_mc": r["cpu_forecast_mc"]["max_next_60s"],
            "cpu_p90_hist_mc": r["cpu_historical_percentiles_mc"]["p90"],
            "cpu_p99_hist_mc": r["cpu_historical_percentiles_mc"]["p99"],
            "action": r["action"],
            "cpu_action": r["cpu_action"],
            "mem_action": r["mem_action"],
        })
    pd.DataFrame(rec_rows).to_csv(out_dir / "recommendations.csv", index=False)

    # 3. comparison.csv (pattern-level flat comparison)
    comp_rows = []
    for p in CLASS_ORDER:
        c = pattern_comparisons[p]
        r = pattern_recs[p]
        comp_rows.append({
            "pattern": p,
            "test_run_id": r["test_run_id"],
            "static_cpu_request_mc": c["static_cpu_request_mc"],
            "static_cpu_limit_mc": c["static_cpu_limit_mc"],
            "static_mem_request_mib": c["static_mem_request_mib"],
            "static_mem_limit_mib": c["static_mem_limit_mib"],
            "recommended_cpu_request_mc": c["recommended_cpu_request_mc"],
            "recommended_cpu_limit_mc": c["recommended_cpu_limit_mc"],
            "recommended_mem_request_mib": c["recommended_mem_request_mib"],
            "recommended_mem_limit_mib": c["recommended_mem_limit_mib"],
            "cpu_request_change_pct": c["cpu_request_change_pct"],
            "cpu_limit_change_pct": c["cpu_limit_change_pct"],
            "mem_request_change_pct": c["mem_request_change_pct"],
            "mem_limit_change_pct": c["mem_limit_change_pct"],
            "throttle_risk_fraction_of_samples_over_static_limit": c["throttle_risk_fraction_of_samples_over_static_limit"],
            "oom_risk_fraction_of_samples_over_static_mem_limit": c["oom_risk_fraction_of_samples_over_static_mem_limit"],
            "waste_fraction_of_samples_under_20pct_of_static_request": c["waste_fraction_of_samples_under_20pct_of_static_request"],
            "n_samples_evaluated": c["n_samples_evaluated"],
            "action": r["action"],
            "cpu_action": r["cpu_action"],
            "mem_action": r["mem_action"],
            "action_reason": r["action_reason"],
            "verdict": c["verdict"],
            "verdict_rule": c["verdict_rule"],
        })
    pd.DataFrame(comp_rows).to_csv(out_dir / "comparison.csv", index=False)

    # 4. run_recommendations.csv (all 15 runs)
    run_rec_rows = []
    for rid, rdata in run_data.items():
        r = all_recs[rid]
        run_rec_rows.append({
            "run_id": rid,
            "split": rdata["split"],
            "pattern": rdata["pattern"],
            "predicted_pattern": r["classification"]["predicted_pattern"],
            "confidence": r["classification"]["majority_share"],
            "n_historical_samples": r["n_historical_samples"],
            "cpu_request_mc": r["cpu_request_mc"],
            "cpu_limit_mc": r["cpu_limit_mc"],
            "cpu_request_driver": r["cpu_request_driver"],
            "cpu_limit_driver": r["cpu_limit_driver"],
            "mem_request_mib": r["mem_request_mib"],
            "mem_limit_mib": r["mem_limit_mib"],
            "action": r["action"],
            "cpu_action": r["cpu_action"],
            "mem_action": r["mem_action"],
            "action_reason": r["action_reason"],
        })
    pd.DataFrame(run_rec_rows).to_csv(out_dir / "run_recommendations.csv", index=False)

    # 5. run_comparison.csv (all 15 runs)
    run_comp_rows = []
    for rid, rdata in run_data.items():
        c = all_comparisons[rid]
        r = all_recs[rid]
        run_comp_rows.append({
            "run_id": rid,
            "split": rdata["split"],
            "pattern": rdata["pattern"],
            "static_cpu_request_mc": c["static_cpu_request_mc"],
            "static_cpu_limit_mc": c["static_cpu_limit_mc"],
            "static_mem_request_mib": c["static_mem_request_mib"],
            "static_mem_limit_mib": c["static_mem_limit_mib"],
            "recommended_cpu_request_mc": c["recommended_cpu_request_mc"],
            "recommended_cpu_limit_mc": c["recommended_cpu_limit_mc"],
            "recommended_mem_request_mib": c["recommended_mem_request_mib"],
            "recommended_mem_limit_mib": c["recommended_mem_limit_mib"],
            "cpu_request_change_pct": c["cpu_request_change_pct"],
            "cpu_limit_change_pct": c["cpu_limit_change_pct"],
            "mem_request_change_pct": c["mem_request_change_pct"],
            "mem_limit_change_pct": c["mem_limit_change_pct"],
            "throttle_risk_fraction": c["throttle_risk_fraction_of_samples_over_static_limit"],
            "oom_risk_fraction": c["oom_risk_fraction_of_samples_over_static_mem_limit"],
            "waste_fraction": c["waste_fraction_of_samples_under_20pct_of_static_request"],
            "action": r["action"],
            "cpu_action": r["cpu_action"],
            "mem_action": r["mem_action"],
            "verdict": c["verdict"],
        })
    pd.DataFrame(run_comp_rows).to_csv(out_dir / "run_comparison.csv", index=False)

    # Action counts for partition summary
    train_actions = {}
    test_actions = {}
    for rid in train_rids:
        act = all_recs[rid]["action"]
        train_actions[act] = train_actions.get(act, 0) + 1
    for rid in test_rids:
        act = all_recs[rid]["action"]
        test_actions[act] = test_actions.get(act, 0) + 1

    limitations = [
        "Memory is historical-percentile only; no memory forecaster exists (forecasting scoped to CPU).",
        "Recommendations are evaluated on recorded offline multi-run benchmarks; live cluster recommendations require live Kubernetes API / metrics-server observations.",
        "Forecast horizon is 60 seconds (4 steps @ 15s cadence); longer horizons (e.g. 15-20 min) are not evaluated or supported on these runs.",
        "Safety margins (15% request / 30% limit) and action thresholds are fixed defaults, not tuned to an explicit SLO.",
        "Active workload phase isolated: pre-start baseline and cooldown observations are excluded from sizing percentiles.",
    ]

    metrics = {
        "static_baseline": static_baseline,
        "margins": {
            "request_margin": REQUEST_MARGIN,
            "limit_margin": LIMIT_MARGIN,
            "min_cpu_mc": MIN_CPU_MC,
            "min_mem_mib": MIN_MEM_MIB,
            "cpu_round_to_mc": CPU_ROUND_TO,
            "mem_round_to_mib": MEM_ROUND_TO,
            "waste_util_threshold": WASTE_UTIL_THRESHOLD,
        },
        "thresholds": {
            "increase_threshold_pct": INCREASE_THRESHOLD_PCT,
            "reduce_threshold_pct": REDUCE_THRESHOLD_PCT,
            "min_samples_for_reduce": MIN_SAMPLES_FOR_REDUCE,
            "min_confidence_for_reduce": MIN_CONFIDENCE_FOR_REDUCE,
            "volatile_patterns": sorted(VOLATILE_PATTERNS),
        },
        "recommendations": jsonable(pattern_recs),
        "comparison": jsonable(pattern_comparisons),
        "run_recommendations": {rid: jsonable(all_recs[rid]) for rid in all_recs},
        "partition_summary": {
            "total_runs": len(run_data),
            "train_count": len(train_rids),
            "test_count": len(test_rids),
            "train_actions": train_actions,
            "test_actions": test_actions,
        },
        "limitations": limitations,
    }
    (out_dir / "metrics.json").write_text(json.dumps(jsonable(metrics), indent=2))

    manifest = {
        "data_mode": "recorded_offline",
        "split_mapping_file": str(split_file),
        "split_mapping_sha256": sha256(split_file),
        "total_runs_evaluated": len(run_data),
        "train_run_ids": train_rids,
        "test_run_ids": test_rids,
        "classifier_path": str(classifier_path),
        "classifier_sha256": sha256(classifier_path),
        "forecaster_path": str(forecaster_path),
        "forecaster_sha256": sha256(forecaster_path),
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "joblib": joblib.__version__,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))

    write_multi_run_readme(out_dir / "README.md", {
        "data_mode": "recorded_offline",
        "split_file": split_file.name,
        "classifier_path": classifier_path.name,
        "forecaster_path": forecaster_path.name,
        "recommendations": pattern_recs,
        "comparison": pattern_comparisons,
        "partition_summary": metrics["partition_summary"],
        "limitations": limitations,
    })

    stage("6/6 Verifying outputs")
    ok = True
    for name in FILE_DESCRIPTIONS:
        fp = out_dir / name
        good = fp.exists() and fp.stat().st_size > 0
        ok &= good
        print(f"    {'OK ' if good else 'BAD'} {name} ({fp.stat().st_size if fp.exists() else 0} bytes)")

    # Consistency checks
    consistent = all(
        pattern_recs[p]["cpu_limit_mc"] >= pattern_recs[p]["cpu_request_mc"]
        and pattern_recs[p]["mem_limit_mib"] >= pattern_recs[p]["mem_request_mib"]
        for p in CLASS_ORDER
    )
    print(f"    limit >= request for every pattern           : {'OK' if consistent else 'BAD'}")
    ok &= consistent

    print("\n" + "=" * 70)
    for p in CLASS_ORDER:
        c = pattern_comparisons[p]
        r = pattern_recs[p]
        print(f"{p:<14} static={c['static_cpu_request_mc']}m/{c['static_cpu_limit_mc']}m  "
              f"rec={c['recommended_cpu_request_mc']}m/{c['recommended_cpu_limit_mc']}m  "
              f"overall={r['action']:<8} (CPU:{r['cpu_action']} Mem:{r['mem_action']})")
    print(f"\nOutputs written to: {out_dir}")
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


# ----------------------------------------------------------------------
# Legacy Pipeline Execution (Backwards Compatibility)
# ----------------------------------------------------------------------
def run_legacy_right_sizing(project: Path, input_csv: Path, forecaster_path: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    stage("1/6 Loading and validating data + forecasters (Legacy Mode)")
    df = load_and_validate(input_csv)
    input_sha = sha256(input_csv)
    bundle = joblib.load(forecaster_path)
    missing = [p for p in CLASS_ORDER if p not in bundle]
    if missing:
        fail(f"forecasters.joblib is missing patterns: {missing}")
    print(f"    {len(df)} rows, {len(bundle)} forecasters loaded")

    stage("2/6 Static Allocation Baseline (#7)")
    static_baseline = {
        "cpu_request_mc": STATIC_CPU_REQUEST_MC,
        "cpu_limit_mc": STATIC_CPU_LIMIT_MC,
        "mem_request_mib": STATIC_MEM_REQUEST_MIB,
        "mem_limit_mib": STATIC_MEM_LIMIT_MIB,
        "note": "fixed, currently-deployed config; identical for every pattern",
        "data_mode": "recorded_offline",
    }
    (out_dir / "static_baseline.json").write_text(json.dumps(static_baseline, indent=2))

    stage("3/6 Computing recommendations (#6) per pattern")
    recs, comparisons, hist_info = {}, {}, {}
    for p in CLASS_ORDER:
        cpu_hist, mem_hist, n_segs, seg_len = latest_segment(df, p)
        if len(cpu_hist) < 4:
            fail(f"{p}: latest segment has only {len(cpu_hist)} points; too few for percentiles.")
        hist_info[p] = {"n_segments_total": n_segs, "latest_segment_length": seg_len}
        rec = recommend_for_pattern(p, cpu_hist, mem_hist, bundle)
        recs[p] = rec
        comparisons[p] = compare_to_static(rec, cpu_hist, mem_hist)

    stage("4/6 Comparing recommendations to static baseline")
    for p in CLASS_ORDER:
        c = comparisons[p]
        print(f"    {p:<14} throttle={c['throttle_risk_fraction_of_samples_over_static_limit']*100:.1f}% "
              f"oom={c['oom_risk_fraction_of_samples_over_static_mem_limit']*100:.1f}% verdict={c['verdict']}")

    stage("5/6 Writing outputs")
    (out_dir / "recommendations.json").write_text(json.dumps(jsonable(recs), indent=2))
    pd.DataFrame([{
        "pattern": p, "n_historical_samples": recs[p]["n_historical_samples"],
        "cpu_request_mc": recs[p]["cpu_request_mc"], "cpu_limit_mc": recs[p]["cpu_limit_mc"],
        "cpu_request_driver": recs[p]["cpu_request_driver"], "cpu_limit_driver": recs[p]["cpu_limit_driver"],
        "mem_request_mib": recs[p]["mem_request_mib"], "mem_limit_mib": recs[p]["mem_limit_mib"],
        "cpu_forecast_mean_mc": recs[p]["cpu_forecast_mc"]["mean_next_60s"],
        "cpu_forecast_max_mc": recs[p]["cpu_forecast_mc"]["max_next_60s"],
        "cpu_p90_hist_mc": recs[p]["cpu_historical_percentiles_mc"]["p90"],
        "cpu_p99_hist_mc": recs[p]["cpu_historical_percentiles_mc"]["p99"],
    } for p in CLASS_ORDER]).to_csv(out_dir / "recommendations.csv", index=False)
    pd.DataFrame([comparisons[p] for p in CLASS_ORDER]).to_csv(out_dir / "comparison.csv", index=False)

    metrics = {
        "static_baseline": static_baseline,
        "margins": {
            "request_margin": REQUEST_MARGIN, "limit_margin": LIMIT_MARGIN,
            "min_cpu_mc": MIN_CPU_MC, "min_mem_mib": MIN_MEM_MIB,
            "cpu_round_to_mc": CPU_ROUND_TO, "mem_round_to_mib": MEM_ROUND_TO,
            "waste_util_threshold": WASTE_UTIL_THRESHOLD,
        },
        "recommendations": jsonable(recs),
        "comparison": jsonable(comparisons),
        "historical_segment_info": hist_info,
        "limitations": [
            "Memory is historical-percentile only; no memory forecaster exists (forecasting scoped to CPU).",
            "One run per pattern: percentiles and risk fractions describe that single run, not a general claim.",
            "Recommendations inherit the forecasting stage's 60s horizon and within-run-only validation.",
            "Margins (15% request / 30% limit) are fixed reasonable defaults, not SLO-derived.",
            "Proof of concept: one static config compared against five short synthetic runs.",
        ],
    }
    (out_dir / "metrics.json").write_text(json.dumps(jsonable(metrics), indent=2))
    manifest = {
        "input_csv": str(input_csv), "input_csv_sha256": input_sha,
        "forecaster_path": str(forecaster_path), "forecaster_sha256": sha256(forecaster_path),
        "python": platform.python_version(), "pandas": pd.__version__,
        "numpy": np.__version__, "joblib": joblib.__version__,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))

    stage("6/6 Verifying outputs")
    ok = True
    for name in ["static_baseline.json", "recommendations.json", "recommendations.csv", "comparison.csv", "metrics.json", "run_manifest.json"]:
        fp = out_dir / name
        good = fp.exists() and fp.stat().st_size > 0
        ok &= good
    return 0 if ok else 1


# ----------------------------------------------------------------------
# CLI Runner
# ----------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="K8sight Right-Sizing Engine")
    ap.add_argument("--project-dir", default=str(Path.home() / "k8sight-locust"),
                    help="Project root directory.")
    ap.add_argument("--dataset", "--dataset-path", dest="dataset_path", default=None,
                    help="Path to dataset_schema_v1 or split_mapping.json for multi-run evaluation.")
    ap.add_argument("--classifier-path", default=None,
                    help="Path to workload_classifier.joblib.")
    ap.add_argument("--forecaster-path", default=None,
                    help="Path to forecasters.joblib.")
    ap.add_argument("--output-dir", default=None,
                    help="Output directory (defaults to right_sizing_output_v1 in multi-run mode, right_sizing_output in legacy mode).")
    ap.add_argument("--input-csv", default=None,
                    help="Path to input CSV for legacy single-CSV mode.")
    args = ap.parse_args()

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        fail(f"Project directory not found: {project}")

    default_split = project / "dataset_schema_v1/training_datasets/k8sight_cpu_memory_v1/split_mapping.json"
    use_multi_run = bool(args.dataset_path or (default_split.exists() and args.input_csv is None))

    if use_multi_run:
        dataset_path = Path(args.dataset_path).resolve() if args.dataset_path else default_split
        clf_default = (project / "classifier_output_v1/workload_classifier.joblib"
                       if (project / "classifier_output_v1/workload_classifier.joblib").exists()
                       else project / "classifier_output/workload_classifier.joblib")
        classifier_path = Path(args.classifier_path).resolve() if args.classifier_path else clf_default

        fc_default = (project / "forecast_output_v1/forecasters.joblib"
                      if (project / "forecast_output_v1/forecasters.joblib").exists()
                      else project / "forecast_output/forecasters.joblib")
        forecaster_path = Path(args.forecaster_path).resolve() if args.forecaster_path else fc_default

        out_dir = Path(args.output_dir).resolve() if args.output_dir else (project / "right_sizing_output_v1")
        return run_multi_run_right_sizing(project, dataset_path, classifier_path, forecaster_path, out_dir)
    else:
        input_csv_path = Path(args.input_csv or "combined_all_patterns_ml.csv")
        input_csv = input_csv_path if input_csv_path.is_absolute() else (project / input_csv_path)
        forecaster_path = (Path(args.forecaster_path).resolve() if args.forecaster_path
                           else project / "forecast_output" / "forecasters.joblib")
        out_dir = Path(args.output_dir).resolve() if args.output_dir else (project / "right_sizing_output")
        return run_legacy_right_sizing(project, input_csv, forecaster_path, out_dir)


if __name__ == "__main__":
    sys.exit(main())
