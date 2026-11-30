"""
K8sight Linux CFS Quota Throttling Telemetry Evaluator

Evaluates Prometheus cgroup CFS counters:
- container_cpu_cfs_throttled_periods_total
- container_cpu_cfs_periods_total

Implements the four standardized telemetry states:
1. MEASURED_ZERO: Zero throttled periods measured with valid, fresh counters.
2. MEASURED_THROTTLED: Active kernel CFS throttling measured (> 0%).
3. TELEMETRY_UNAVAILABLE: Metrics missing from Prometheus or insufficient samples (< 2).
4. STALE_OR_RESET: Counter reset, scrape gap, stale timestamps, or non-incrementing periods.
"""

from typing import Optional, List, Tuple, Dict, Any
import time

CFS_STATE_MEASURED_ZERO = "MEASURED_ZERO"
CFS_STATE_MEASURED_THROTTLED = "MEASURED_THROTTLED"
CFS_STATE_TELEMETRY_UNAVAILABLE = "TELEMETRY_UNAVAILABLE"
CFS_STATE_STALE_OR_RESET = "STALE_OR_RESET"


def evaluate_cfs_telemetry(
    throttled_series: Optional[List[Any]],
    periods_series: Optional[List[Any]],
    step_seconds: int = 15,
    max_gap_seconds: float = 45.0,
    evaluation_time: Optional[float] = None,
    freshness_threshold: float = 60.0,
) -> Dict[str, Any]:
    """
    Evaluates raw Prometheus range query results for CFS throttled and total periods.

    Parameters
    ----------
    throttled_series : list of [timestamp, str/float]
        Raw values for container_cpu_cfs_throttled_periods_total.
    periods_series : list of [timestamp, str/float]
        Raw values for container_cpu_cfs_periods_total.
    step_seconds : int, default 15
        Expected Prometheus scraping interval.
    max_gap_seconds : float, default 45.0
        Maximum allowable elapsed time between consecutive samples before flagging scrape gap.
    evaluation_time : float, optional
        Current wall-clock epoch timestamp. Defaults to time.time().
    freshness_threshold : float, default 60.0
        Maximum age in seconds of the newest sample relative to evaluation_time.

    Returns
    -------
    dict
        - state: One of MEASURED_ZERO, MEASURED_THROTTLED, TELEMETRY_UNAVAILABLE, STALE_OR_RESET
        - is_valid: True only for MEASURED_ZERO and MEASURED_THROTTLED
        - throttling_ratio: float in [0.0, 1.0] (or 0.0 if not measured)
        - throttling_pct: float in [0.0, 100.0]
        - delta_throttled: float
        - delta_periods: float
        - sample_count: int
        - window_start_epoch: int or None
        - window_end_epoch: int or None
        - reason: str
    """
    if evaluation_time is None:
        evaluation_time = time.time()

    # 1. State: TELEMETRY_UNAVAILABLE (Missing or empty series)
    if not throttled_series or not periods_series:
        return {
            "state": CFS_STATE_TELEMETRY_UNAVAILABLE,
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": 0.0,
            "delta_periods": 0.0,
            "sample_count": 0,
            "window_start_epoch": None,
            "window_end_epoch": None,
            "reason": "CFS metrics series missing or empty in Prometheus query response",
        }

    # Parse and align by timestamp
    try:
        throt_map = {int(ts): float(val) for ts, val in throttled_series}
        per_map = {int(ts): float(val) for ts, val in periods_series}
    except (ValueError, TypeError, IndexError) as err:
        return {
            "state": CFS_STATE_TELEMETRY_UNAVAILABLE,
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": 0.0,
            "delta_periods": 0.0,
            "sample_count": 0,
            "window_start_epoch": None,
            "window_end_epoch": None,
            "reason": f"Malformed CFS telemetry points: {err}",
        }

    common_ts = sorted(set(throt_map.keys()) & set(per_map.keys()))

    if len(common_ts) < 2:
        return {
            "state": CFS_STATE_TELEMETRY_UNAVAILABLE,
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": 0.0,
            "delta_periods": 0.0,
            "sample_count": len(common_ts),
            "window_start_epoch": common_ts[0] if common_ts else None,
            "window_end_epoch": common_ts[-1] if common_ts else None,
            "reason": f"Insufficient aligned CFS samples ({len(common_ts)} < 2 required to compute deltas)",
        }

    first_ts = common_ts[0]
    last_ts = common_ts[-1]

    # 2. State: STALE_OR_RESET (Sample age freshness check)
    age_seconds = float(evaluation_time - last_ts)
    if age_seconds > freshness_threshold:
        return {
            "state": CFS_STATE_STALE_OR_RESET,
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": 0.0,
            "delta_periods": 0.0,
            "sample_count": len(common_ts),
            "window_start_epoch": first_ts,
            "window_end_epoch": last_ts,
            "reason": f"Latest CFS sample is stale ({age_seconds:.1f}s old > {freshness_threshold:.1f}s threshold)",
        }

    # 3. State: STALE_OR_RESET (Scrape gaps and counter resets between adjacent samples)
    for i in range(1, len(common_ts)):
        prev_t = common_ts[i - 1]
        curr_t = common_ts[i]
        dt = curr_t - prev_t

        if dt > max_gap_seconds:
            return {
                "state": CFS_STATE_STALE_OR_RESET,
                "is_valid": False,
                "throttling_ratio": 0.0,
                "throttling_pct": 0.0,
                "delta_throttled": 0.0,
                "delta_periods": 0.0,
                "sample_count": len(common_ts),
                "window_start_epoch": first_ts,
                "window_end_epoch": last_ts,
                "reason": f"Scrape gap of {dt:.1f}s detected between timestamps {prev_t} and {curr_t} (max allowable: {max_gap_seconds:.1f}s)",
            }

        dp = per_map[curr_t] - per_map[prev_t]
        dt_throt = throt_map[curr_t] - throt_map[prev_t]

        if dp < 0 or dt_throt < 0:
            return {
                "state": CFS_STATE_STALE_OR_RESET,
                "is_valid": False,
                "throttling_ratio": 0.0,
                "throttling_pct": 0.0,
                "delta_throttled": 0.0,
                "delta_periods": 0.0,
                "sample_count": len(common_ts),
                "window_start_epoch": first_ts,
                "window_end_epoch": last_ts,
                "reason": f"CFS counter reset detected at timestamp {curr_t} (delta_periods={dp}, delta_throttled={dt_throt})",
            }

    # Window-level total deltas
    total_delta_periods = float(per_map[last_ts] - per_map[first_ts])
    total_delta_throttled = float(throt_map[last_ts] - throt_map[first_ts])

    if total_delta_periods <= 0:
        return {
            "state": CFS_STATE_STALE_OR_RESET,
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": total_delta_throttled,
            "delta_periods": total_delta_periods,
            "sample_count": len(common_ts),
            "window_start_epoch": first_ts,
            "window_end_epoch": last_ts,
            "reason": f"Zero CFS periods elapsed over observation window ({total_delta_periods} periods; container inactive or unconstrained)",
        }

    ratio = total_delta_throttled / total_delta_periods
    # Guard against float rounding anomalies
    ratio = max(0.0, min(1.0, ratio))
    pct = round(ratio * 100.0, 2)

    # 4. State: MEASURED_ZERO vs MEASURED_THROTTLED
    if total_delta_throttled <= 0.0 or ratio <= 0.0:
        return {
            "state": CFS_STATE_MEASURED_ZERO,
            "is_valid": True,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "delta_throttled": 0.0,
            "delta_periods": total_delta_periods,
            "sample_count": len(common_ts),
            "window_start_epoch": first_ts,
            "window_end_epoch": last_ts,
            "reason": f"Zero throttled periods measured across {int(total_delta_periods)} quota periods ({last_ts - first_ts}s window)",
        }
    else:
        return {
            "state": CFS_STATE_MEASURED_THROTTLED,
            "is_valid": True,
            "throttling_ratio": ratio,
            "throttling_pct": pct,
            "delta_throttled": total_delta_throttled,
            "delta_periods": total_delta_periods,
            "sample_count": len(common_ts),
            "window_start_epoch": first_ts,
            "window_end_epoch": last_ts,
            "reason": f"Active CFS throttling measured: {int(total_delta_throttled)} of {int(total_delta_periods)} periods throttled ({pct}%)",
        }
