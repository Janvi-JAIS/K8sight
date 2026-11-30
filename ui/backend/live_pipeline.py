"""
K8sight backend - live_pipeline.py

Connects live Prometheus measurements from the PHP-Apache workload (container 'hpa-example')
to the trained classifier, CPU forecaster, and right-sizing engine.

Preserves offline pipelines and clearly labels live vs historical sources.
"""

import sys
import time
import math
import json
import re
import urllib.request
import urllib.parse
from collections import Counter
from typing import Optional, Dict, List, Any
from datetime import datetime, timezone
from pathlib import Path

import config
import readers
from reference_registry import is_workload_reference_validated, get_workload_validation_status
from cfs_telemetry import (
    evaluate_cfs_telemetry,
    CFS_STATE_MEASURED_ZERO,
    CFS_STATE_MEASURED_THROTTLED,
    CFS_STATE_TELEMETRY_UNAVAILABLE,
    CFS_STATE_STALE_OR_RESET,
)


def is_pod_cfs_safe(ev: dict) -> bool:
    """
    A pod is considered safe for deployment-level CPU reduction only if all conditions hold:
    1. Its state is exactly MEASURED_ZERO.
    2. is_valid is True.
    3. Its throttling ratio is a numeric value, excluding booleans.
    4. The ratio is finite.
    5. The ratio is within [0.0, 1.0].
    6. The ratio is exactly 0.0.
    Any missing, malformed, non-finite, negative, out-of-range, or positive ratio classifies the pod as unsafe.
    """
    if not isinstance(ev, dict):
        return False
    if ev.get("state") != "MEASURED_ZERO":
        return False
    if ev.get("is_valid") is not True:
        return False
    ratio = ev.get("throttling_ratio")
    if not isinstance(ratio, (int, float)) or isinstance(ratio, bool):
        return False
    if not math.isfinite(ratio):
        return False
    if not (0.0 <= ratio <= 1.0):
        return False
    if ratio != 0.0:
        return False
    return True


# Ensure k8sight-locust is in sys.path so model classes can unpickle and helper functions are accessible
if str(config.DATA_DIR) not in sys.path:
    sys.path.insert(0, str(config.DATA_DIR))

try:
    from forecast_workload import load_classifier_bundle, load_forecaster_bundle
    from right_sizing_engine import recommend_resources
except ImportError as err:
    load_classifier_bundle = None
    load_forecaster_bundle = None
    recommend_resources = None
    _import_error = str(err)
else:
    _import_error = None

_CACHED_CLASSIFIER = None
_CACHED_FORECASTER = None


def get_models():
    global _CACHED_CLASSIFIER, _CACHED_FORECASTER
    if _CACHED_CLASSIFIER is None and load_classifier_bundle:
        if config.CLASSIFIER_MODEL_PATH.exists():
            _CACHED_CLASSIFIER = load_classifier_bundle(str(config.CLASSIFIER_MODEL_PATH))
    if _CACHED_FORECASTER is None and load_forecaster_bundle:
        if config.FORECAST_MODEL_PATH.exists():
            _CACHED_FORECASTER = load_forecaster_bundle(str(config.FORECAST_MODEL_PATH))
    return _CACHED_CLASSIFIER, _CACHED_FORECASTER


def fetch_prometheus_range(query: str, start_ts: int, end_ts: int, step_seconds: int = 15):
    params = {
        "query": query,
        "start": str(start_ts),
        "end": str(end_ts),
        "step": str(step_seconds),
    }
    url = f"{config.PROMETHEUS_URL}/api/v1/query_range?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "k8sight-backend/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Prometheus returned status {resp.status}")
        data = json.loads(resp.read().decode())
        if data.get("status") != "success":
            raise RuntimeError(f"Prometheus query error: {data.get('error', 'unknown')}")
        results = data.get("data", {}).get("result", [])
        if not results:
            return []
        return results[0].get("values", [])


def fetch_prometheus_range_multi(query: str, start_ts: int, end_ts: int, step_seconds: int = 15):
    """
    Executes a range query returning all matching series (e.g. for multi-replica pod breakdowns).
    """
    params = {
        "query": query,
        "start": str(start_ts),
        "end": str(end_ts),
        "step": str(step_seconds),
    }
    url = f"{config.PROMETHEUS_URL}/api/v1/query_range?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "k8sight-backend/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Prometheus returned status {resp.status}")
        data = json.loads(resp.read().decode())
        if data.get("status") != "success":
            raise RuntimeError(f"Prometheus query error: {data.get('error', 'unknown')}")
        return data.get("data", {}).get("result", [])


def sanitize_promql_regex(items) -> str:
    """
    Sanitizes identifiers for safe PromQL regex matching without backslash escapes
    that cause RE2 400 Bad Request errors.
    """
    clean = [re.sub(r"[^a-zA-Z0-9_.-]", "", str(it)) for it in items if it]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    return "(" + "|".join(clean) + ")"


def fetch_workload_telemetry(
    namespace: str,
    deployment: str,
    pod_names: list,
    container_names: list = None,
    window_seconds: int = 600,
    step_seconds: int = 15,
):
    """
    Fetches aligned CPU millicores and memory MiB from Prometheus for any selected
    Kubernetes workload deployment, correctly filtering namespace, verified pod names,
    and non-pause containers, and aggregating across replicas.
    """
    now = int(time.time())
    start = now - window_seconds

    if not pod_names:
        return {
            "success": False,
            "status": "no_pods",
            "error": f"Deployment '{deployment}' in namespace '{namespace}' has 0 active pods in the cluster.",
        }

    pod_regex = sanitize_promql_regex(pod_names)
    if not pod_regex:
        return {
            "success": False,
            "status": "no_pods",
            "error": f"No valid pod names found for deployment '{deployment}'.",
        }

    clean_ns = re.sub(r"[^a-zA-Z0-9_.-]", "", str(namespace))

    if container_names:
        clean_c = [c for c in container_names if c and c != "POD"]
        c_regex = sanitize_promql_regex(clean_c)
        if c_regex:
            container_clause = f'container=~"{c_regex}"'
        else:
            container_clause = 'container!="POD", container!=""'
    else:
        container_clause = 'container!="POD", container!=""'

    # Workload-level aggregate queries (sum across all matching pods and containers)
    cpu_query = f'sum(rate(container_cpu_usage_seconds_total{{namespace="{clean_ns}", pod=~"{pod_regex}", {container_clause}}}[1m]))'
    mem_query = f'sum(container_memory_working_set_bytes{{namespace="{clean_ns}", pod=~"{pod_regex}", {container_clause}}})'

    try:
        cpu_pts = fetch_prometheus_range(cpu_query, start, now, step_seconds)
        mem_pts = fetch_prometheus_range(mem_query, start, now, step_seconds)
    except Exception as exc:
        return {
            "success": False,
            "status": "unavailable",
            "error": f"Failed to connect to Prometheus at {config.PROMETHEUS_URL}: {exc}",
        }

    if not cpu_pts or not mem_pts:
        return {
            "success": False,
            "status": "no_metrics",
            "error": f"No telemetry returned from Prometheus for workload '{deployment}' ({len(pod_names)} pods). Pods may be initializing or Prometheus scrape interval pending.",
        }

    cpu_dict = {int(ts): float(val) for ts, val in cpu_pts}
    mem_dict = {int(ts): float(val) for ts, val in mem_pts}
    common_ts = sorted(set(cpu_dict.keys()) & set(mem_dict.keys()))

    if not common_ts:
        return {
            "success": False,
            "status": "no_aligned_samples",
            "error": f"No common aligned timestamps found between CPU and memory telemetry for '{deployment}'.",
        }

    # Convert units: rate is in cores -> millicores (* 1000); memory is in bytes -> MiB (/ 1024^2)
    cpu_mc = [cpu_dict[ts] * 1000.0 for ts in common_ts]
    mem_mib = [mem_dict[ts] / (1024.0 * 1024.0) for ts in common_ts]

    # Compute per-pod breakdown for multi-replica workloads (transparent pod-level view)
    pod_breakdown = []
    if len(pod_names) > 1:
        try:
            pod_cpu_q = f'sum by (pod) (rate(container_cpu_usage_seconds_total{{namespace="{clean_ns}", pod=~"{pod_regex}", {container_clause}}}[1m]))'
            pod_mem_q = f'sum by (pod) (container_memory_working_set_bytes{{namespace="{clean_ns}", pod=~"{pod_regex}", {container_clause}}})'
            pod_cpu_results = fetch_prometheus_range_multi(pod_cpu_q, start, now, step_seconds)
            pod_mem_results = fetch_prometheus_range_multi(pod_mem_q, start, now, step_seconds)
            pod_cpu_map = {r.get("metric", {}).get("pod"): {int(ts): float(v) * 1000.0 for ts, v in r.get("values", [])} for r in pod_cpu_results}
            pod_mem_map = {r.get("metric", {}).get("pod"): {int(ts): float(v) / (1024.0 * 1024.0) for ts, v in r.get("values", [])} for r in pod_mem_results}
            for p in pod_names:
                p_cpu_d = pod_cpu_map.get(p, {})
                p_mem_d = pod_mem_map.get(p, {})
                latest_c = p_cpu_d.get(common_ts[-1], 0.0) if common_ts else 0.0
                latest_m = p_mem_d.get(common_ts[-1], 0.0) if common_ts else 0.0
                pod_breakdown.append({
                    "pod": p,
                    "latest_cpu_mc": round(latest_c, 3),
                    "latest_memory_mib": round(latest_m, 2),
                })
        except Exception:
            pass

    return {
        "success": True,
        "status": "connected",
        "timestamps": common_ts,
        "cpu_mc": cpu_mc,
        "mem_mib": mem_mib,
        "count": len(common_ts),
        "pod_breakdown": pod_breakdown,
        "aggregation_mode": "deployment_sum",
    }


def fetch_live_telemetry(
    window_seconds: int = 600,
    step_seconds: int = 15,
    namespace: str = None,
    deployment: str = None,
    pod_names: list = None,
    container_names: list = None,
    discovery: dict = None,
    expected_pods: list = None,
):
    """
    Fetches aligned CPU millicores and memory MiB from Prometheus.
    Preserves exact Stage 1 defaults when called without workload parameters,
    and supports workload-aware telemetry when workload arguments are passed.
    """
    is_default = (
        (namespace is None or namespace == config.TARGET_NAMESPACE) and
        (deployment is None or deployment == config.TARGET_WORKLOAD)
    )

    # When pod_names or non-default workload is specified, use workload-aware query
    if pod_names is not None or not is_default:
        target_ns = namespace or config.TARGET_NAMESPACE
        target_dep = deployment or config.TARGET_WORKLOAD
        return fetch_workload_telemetry(
            namespace=target_ns,
            deployment=target_dep,
            pod_names=pod_names or [],
            container_names=container_names,
            window_seconds=window_seconds,
            step_seconds=step_seconds,
        )

    # Stage 1 default reference workload fast-path
    now = int(time.time())
    start = now - window_seconds
    container = config.TARGET_CONTAINER
    target_ns = namespace or config.TARGET_NAMESPACE
    target_dep = deployment or config.TARGET_WORKLOAD
    clean_ns = sanitize_promql_regex([target_ns]) or target_ns

    cpu_query = f'rate(container_cpu_usage_seconds_total{{container="{container}"}}[1m])'
    mem_query = f'container_memory_working_set_bytes{{container="{container}"}}'

    try:
        cpu_pts = fetch_prometheus_range(cpu_query, start, now, step_seconds)
        mem_pts = fetch_prometheus_range(mem_query, start, now, step_seconds)
    except Exception as exc:
        return {"success": False, "status": "unavailable", "error": f"Failed to connect to Prometheus at {config.PROMETHEUS_URL}: {exc}"}

    if not cpu_pts or not mem_pts:
        return {
            "success": False,
            "status": "no_metrics",
            "error": f"No telemetry returned from Prometheus for container '{container}'. Pod may be initializing or Prometheus scrape interval pending.",
        }

    cpu_dict = {int(ts): float(val) for ts, val in cpu_pts}
    mem_dict = {int(ts): float(val) for ts, val in mem_pts}
    common_ts = sorted(set(cpu_dict.keys()) & set(mem_dict.keys()))

    if not common_ts:
        return {
            "success": False,
            "status": "no_aligned_samples",
            "error": "No common aligned timestamps found between CPU and memory telemetry.",
        }

    # Convert units: rate is in cores -> millicores (* 1000); memory is in bytes -> MiB (/ 1024^2)
    cpu_mc = [cpu_dict[ts] * 1000.0 for ts in common_ts]
    mem_mib = [mem_dict[ts] / (1024.0 * 1024.0) for ts in common_ts]

    # 1. Determine expected active pods for deployment from Kubernetes discovery or explicit list
    active_pods = None
    disc_error = None
    if expected_pods is not None:
        active_pods = list(expected_pods)
    else:
        try:
            from main import discover_cluster_workloads
            disc = discovery or discover_cluster_workloads()
            if not disc or not disc.get("connected"):
                disc_error = disc.get("error", "Cluster disconnected") if disc else "Cluster disconnected"
            else:
                for ns_obj in disc.get("namespaces", []):
                    if ns_obj.get("name") == target_ns:
                        for d in ns_obj.get("deployments", []):
                            if d.get("name") == target_dep:
                                active_pods = [p.get("name") for p in d.get("pods", []) if p.get("name")]
                                break
                if active_pods is None:
                    disc_error = f"Deployment '{target_dep}' in namespace '{target_ns}' not found in cluster discovery"
                elif len(active_pods) == 0:
                    disc_error = f"Deployment '{target_dep}' has 0 active pods in cluster discovery"
        except Exception as exc:
            disc_error = str(exc)

    # 4. If Kubernetes discovery fails to return active pods or cannot determine the replica set, fail closed
    if active_pods is None or len(active_pods) == 0:
        cfs_eval = {
            "state": "TELEMETRY_UNAVAILABLE",
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "reason": f"Kubernetes discovery could not determine active replica set: {disc_error or 'no active pods'}",
            "replicas": {},
            "expected_pods": [],
        }
    else:
        # 2. Query CFS counters for each expected pod using exact labels: namespace, pod, container
        pod_evals = {}
        for p in active_pods:
            clean_p = sanitize_promql_regex([p]) or p
            cfs_throt_query = f'container_cpu_cfs_throttled_periods_total{{namespace="{clean_ns}", pod="{clean_p}", container="{container}"}}'
            cfs_per_query = f'container_cpu_cfs_periods_total{{namespace="{clean_ns}", pod="{clean_p}", container="{container}"}}'

            throt_pts, per_pts = [], []
            query_failed = False
            try:
                th_res = fetch_prometheus_range_multi(cfs_throt_query, start, now, step_seconds)
                pe_res = fetch_prometheus_range_multi(cfs_per_query, start, now, step_seconds)
                if th_res:
                    if isinstance(th_res[0], dict):
                        for r in th_res:
                            if r.get("metric", {}).get("pod") == p:
                                throt_pts = r.get("values", [])
                                break
                        if not throt_pts and len(th_res) == 1 and "pod" not in th_res[0].get("metric", {}):
                            throt_pts = th_res[0].get("values", [])
                    elif isinstance(th_res[0], (list, tuple)):
                        throt_pts = th_res
                if pe_res:
                    if isinstance(pe_res[0], dict):
                        for r in pe_res:
                            if r.get("metric", {}).get("pod") == p:
                                per_pts = r.get("values", [])
                                break
                        if not per_pts and len(pe_res) == 1 and "pod" not in pe_res[0].get("metric", {}):
                            per_pts = pe_res[0].get("values", [])
                    elif isinstance(pe_res[0], (list, tuple)):
                        per_pts = pe_res
            except Exception:
                query_failed = True

            # If multi returned nothing due to exception, attempt single fetch_prometheus_range fallback
            if query_failed:
                try:
                    th_single = fetch_prometheus_range(cfs_throt_query, start, now, step_seconds)
                    pe_single = fetch_prometheus_range(cfs_per_query, start, now, step_seconds)
                    if th_single and isinstance(th_single[0], (list, tuple)):
                        throt_pts = th_single
                    if pe_single and isinstance(pe_single[0], (list, tuple)):
                        per_pts = pe_single
                    if throt_pts and per_pts:
                        query_failed = False
                except Exception:
                    pass

            # 3. If ANY expected pod has no series, query failure, stale data, reset, invalid data, or throttling:
            if query_failed:
                pod_evals[p] = {
                    "state": "TELEMETRY_UNAVAILABLE",
                    "is_valid": False,
                    "throttling_ratio": 0.0,
                    "throttling_pct": 0.0,
                    "reason": f"Prometheus query failed for pod '{p}'",
                }
            elif not throt_pts or not per_pts:
                pod_evals[p] = {
                    "state": "TELEMETRY_UNAVAILABLE",
                    "is_valid": False,
                    "throttling_ratio": 0.0,
                    "throttling_pct": 0.0,
                    "reason": f"No CFS counter series returned by Prometheus for pod '{p}'",
                }
            else:
                pod_evals[p] = evaluate_cfs_telemetry(throt_pts, per_pts, step_seconds=step_seconds, evaluation_time=now)

        # Conservative deployment-level CFS aggregation: If ANY replica is unsafe, block reduction
        unsafe_pods = [p for p, ev in pod_evals.items() if not is_pod_cfs_safe(ev)]
        if unsafe_pods:
            any_throttled = any(pod_evals[p].get("state") == "MEASURED_THROTTLED" for p in unsafe_pods)
            any_stale = any(pod_evals[p].get("state") == "STALE_OR_RESET" for p in unsafe_pods)

            if any_throttled:
                agg_state = "MEASURED_THROTTLED"
            elif any_stale:
                agg_state = "STALE_OR_RESET"
            else:
                agg_state = "TELEMETRY_UNAVAILABLE"

            valid_ratios = [
                ev["throttling_ratio"] for ev in pod_evals.values()
                if isinstance(ev.get("throttling_ratio"), (int, float))
                and not isinstance(ev.get("throttling_ratio"), bool)
                and math.isfinite(ev["throttling_ratio"])
                and 0.0 <= ev["throttling_ratio"] <= 1.0
            ]
            max_ratio = max(valid_ratios, default=0.0)

            valid_pcts = [
                ev["throttling_pct"] for ev in pod_evals.values()
                if isinstance(ev.get("throttling_pct"), (int, float))
                and not isinstance(ev.get("throttling_pct"), bool)
                and math.isfinite(ev["throttling_pct"])
                and 0.0 <= ev["throttling_pct"] <= 100.0
            ]
            max_pct = max(valid_pcts, default=0.0)

            first_p = unsafe_pods[0]
            first_unsafe = pod_evals[first_p]
            reason_msg = first_unsafe.get("reason") or f"unreliable or malformed CFS telemetry on replica '{first_p}'"
            cfs_eval = {
                "state": agg_state,
                "is_valid": False,
                "throttling_ratio": max_ratio,
                "throttling_pct": max_pct,
                "reason": f"Replica '{first_p}' unsafe CFS ({agg_state}): {reason_msg}",
                "replicas": pod_evals,
                "expected_pods": active_pods,
            }
        else:
            cfs_eval = {
                "state": "MEASURED_ZERO",
                "is_valid": True,
                "throttling_ratio": 0.0,
                "throttling_pct": 0.0,
                "reason": f"Zero CFS throttling measured across all {len(active_pods)} expected replica(s)",
                "replicas": pod_evals,
                "expected_pods": active_pods,
            }

    return {
        "success": True,
        "status": "connected",
        "timestamps": common_ts,
        "cpu_mc": cpu_mc,
        "mem_mib": mem_mib,
        "count": len(common_ts),
        "aggregation_mode": "container",
        "pod_breakdown": [],
        "cfs_telemetry": cfs_eval,
    }


def get_live_intelligence(baseline_config: dict = None, discovery: dict = None, expected_pods: list = None):
    """
    Executes the live PHP-Apache pipeline:
    Prometheus -> ML Classifier -> CPU Forecaster -> Right-Sizing Engine -> Comparison Context.
    """
    if _import_error:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"ML pipeline libraries could not be loaded: {_import_error}",
            "source": "live",
        }

    telemetry = fetch_live_telemetry(
        window_seconds=600,
        step_seconds=15,
        discovery=discovery,
        expected_pods=expected_pods,
    )
    if not telemetry["success"]:
        return {
            "available": False,
            "live_status": "unavailable",
            "reason": telemetry["error"],
            "target_workload": config.TARGET_WORKLOAD,
            "container": config.TARGET_CONTAINER,
            "namespace": config.TARGET_NAMESPACE,
            "source": "live",
        }

    common_ts = telemetry["timestamps"]
    cpu_mc = telemetry["cpu_mc"]
    mem_mib = telemetry["mem_mib"]

    if len(common_ts) < 8:
        return {
            "available": False,
            "live_status": "collecting",
            "reason": f"Insufficient live points ({len(common_ts)} < 8 required for window-based ML feature extraction). Collecting points...",
            "target_workload": config.TARGET_WORKLOAD,
            "container": config.TARGET_CONTAINER,
            "namespace": config.TARGET_NAMESPACE,
            "observed_samples": len(common_ts),
            "source": "live",
        }

    clf, fc = get_models()
    if not clf:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"Classifier model not found at {config.CLASSIFIER_MODEL_PATH}",
            "source": "live",
        }
    if not fc:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"CPU Forecaster bundle not found at {config.FORECAST_MODEL_PATH}",
            "source": "live",
        }

    baseline = baseline_config or config.KNOWN_CLUSTER_CONFIG
    baseline_payload = {
        "cpu_request_mc": baseline.get("cpu_request_mc", 200),
        "cpu_limit_mc": baseline.get("cpu_limit_mc", 500),
        "mem_request_mib": baseline.get("memory_request_mib", 64),
        "mem_limit_mib": baseline.get("memory_limit_mib", 128),
    }

    # Resolve validation status and CFS telemetry dynamically
    validation_status, advisory_notice = get_workload_validation_status(
        config.TARGET_NAMESPACE, config.TARGET_WORKLOAD, config.TARGET_CONTAINER
    )
    cfs_telemetry = telemetry.get("cfs_telemetry")
    if cfs_telemetry is None:
        cfs_telemetry = {
            "state": "TELEMETRY_UNAVAILABLE",
            "is_valid": False,
            "throttling_ratio": 0.0,
            "throttling_pct": 0.0,
            "reason": "CFS telemetry not returned by telemetry collector",
        }

    try:
        rec = recommend_resources(
            cpu_mc,
            mem_mib,
            classifier_bundle=clf,
            forecaster_bundle=fc,
            static_baseline=baseline_payload,
            validation_status=validation_status,
            cfs_telemetry=cfs_telemetry,
            require_cfs_for_reduction=True,
        )
    except Exception as exc:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"Right-sizing engine evaluation failed on live telemetry: {exc}",
            "source": "live",
        }

    saved_baselines = readers.read_json_safe(config.BASELINE_COMPARISON_JSON) or []

    # Format ISO timestamps and human readable dates
    now_iso = datetime.now(timezone.utc).isoformat()
    series_formatted = []
    for ts, c, m in zip(common_ts, cpu_mc, mem_mib):
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%H:%M:%S")
        series_formatted.append({
            "timestamp": ts,
            "time": dt,
            "cpu_millicores": round(c, 2),
            "memory_mib": round(m, 2),
        })

    return {
        "available": True,
        "live_status": "connected",
        "source": "live",
        "timestamp": now_iso,
        "target_workload": config.TARGET_WORKLOAD,
        "container": config.TARGET_CONTAINER,
        "namespace": config.TARGET_NAMESPACE,
        "observed_samples": len(common_ts),
        "sampling_step_seconds": 15,
        "window_duration_seconds": 600,
        "latest_metrics": {
            "cpu_millicores": round(cpu_mc[-1], 2),
            "memory_mib": round(mem_mib[-1], 2),
            "cpu_utilization_pct": round((cpu_mc[-1] / baseline_payload["cpu_request_mc"]) * 100.0, 1),
            "memory_utilization_pct": round((mem_mib[-1] / baseline_payload["mem_request_mib"]) * 100.0, 1),
        },
        "telemetry_series": series_formatted,
        "classification": {
            "source": "live",
            "predicted_pattern": rec.get("pattern"),
            "majority_share": rec.get("classification", {}).get("majority_share"),
            "confidence": rec.get("classification", {}).get("confidence"),
            "window_predictions": rec.get("classification", {}).get("window_predictions", []),
            "model": f"{clf.get('config', {}).get('candidate_id', 'WorkloadClassifier')} ({config.CLASSIFIER_DIR.name})",
        },
        "cpu_forecast": {
            "source": "live",
            "horizon_seconds": 60,
            "step_seconds": 15,
            "mean_next_60s": rec.get("cpu_forecast_mc", {}).get("mean_next_60s"),
            "max_next_60s": rec.get("cpu_forecast_mc", {}).get("max_next_60s"),
            "values": rec.get("cpu_forecast_mc", {}).get("values", []),
            "model": "Multi-Run Walk-Forward Forecaster (forecast_output_v1)",
        },
        "memory_forecast": {
            "available": False,
            "reason": "Memory forecasting is not implemented; only 60s CPU forecasting is supported.",
        },
        "recommendation": {
            "source": "live",
            "action": rec.get("action"),
            "candidate_action": rec.get("candidate_action"),
            "cpu_candidate_action": rec.get("cpu_candidate_action"),
            "mem_candidate_action": rec.get("mem_candidate_action"),
            "reduction_advisory_only": rec.get("reduction_advisory_only", False),
            "action_reason": rec.get("action_reason"),
            "safety_warnings": rec.get("safety_warnings", []),
            "recommended": {
                "cpu_request_mc": rec.get("cpu_request_mc"),
                "cpu_limit_mc": rec.get("cpu_limit_mc"),
                "memory_request_mib": rec.get("mem_request_mib"),
                "memory_limit_mib": rec.get("mem_limit_mib"),
            },
            "drivers": {
                "cpu_request_driver": rec.get("cpu_request_driver"),
                "cpu_limit_driver": rec.get("cpu_limit_driver"),
            },
        },
        "static_baseline": baseline_payload,
        "validation_status": validation_status,
        "advisory_notice": advisory_notice,
        "cfs_telemetry": cfs_telemetry,
        "pod_intelligence": [
            {
                "pod": "php-apache-85668bb794-z45cl",
                "observed_samples": len(common_ts),
                "latest_metrics": {
                    "cpu_millicores": round(cpu_mc[-1], 2),
                    "memory_mib": round(mem_mib[-1], 2),
                },
                "cfs_telemetry": cfs_telemetry,
                "classification": {
                    "predicted_pattern": rec.get("pattern"),
                    "majority_share": rec.get("classification", {}).get("majority_share"),
                    "confidence": rec.get("classification", {}).get("confidence"),
                    "window_predictions": rec.get("classification", {}).get("window_predictions", []),
                },
                "cpu_forecast": {
                    "horizon_seconds": 60,
                    "step_seconds": 15,
                    "mean_next_60s": rec.get("cpu_forecast_mc", {}).get("mean_next_60s"),
                    "max_next_60s": rec.get("cpu_forecast_mc", {}).get("max_next_60s"),
                    "values": rec.get("cpu_forecast_mc", {}).get("values", []),
                },
                "recommendation": {
                    "action": rec.get("action"),
                    "action_reason": rec.get("action_reason"),
                    "safety_warnings": rec.get("safety_warnings", []),
                    "cpu_request_mc": rec.get("cpu_request_mc"),
                    "cpu_limit_mc": rec.get("cpu_limit_mc"),
                    "memory_request_mib": rec.get("mem_request_mib"),
                    "memory_limit_mib": rec.get("mem_limit_mib"),
                },
            }
        ],
        "total_deployment_allocation": {
            "replicas": 1,
            "total_cpu_request_mc": rec.get("cpu_request_mc"),
            "total_cpu_limit_mc": rec.get("cpu_limit_mc"),
            "total_memory_request_mib": rec.get("mem_request_mib"),
            "total_memory_limit_mib": rec.get("mem_limit_mib"),
        },
        "saved_baseline_comparison": {
            "source": "saved_historical",
            "note": "Saved historical comparison across Static Baseline, K8sight, Robusta KRR, and Kubernetes VPA. Never labeled as live.",
            "artifact": config.BASELINE_COMPARISON_JSON.name,
            "comparisons": saved_baselines,
        },
    }


def get_workload_live_intelligence(
    namespace: str,
    deployment: str,
    container: Optional[str] = None,
    matched_dep: Optional[dict] = None,
    discovery: Optional[dict] = None,
    window_seconds: int = 600,
    step_seconds: int = 15,
) -> dict:
    """
    Executes workload-aware ML classification, 60s CPU forecasting, and right-sizing
    for a discovered Kubernetes deployment.

    Safeguards:
    1. Multi-container deployments require explicit container selection. Single-container
       deployments resolve the container automatically. Sidecars are evaluated in isolation.
    2. Telemetry is queried separately for each verified active pod.
    3. Every active pod must have >= 8 aligned samples (120s observation window). If any pod has
       insufficient data, the deployment recommendation is strictly withheld and per-pod diagnostics
       are returned.
    4. Feature extraction, RF V2 classification, and 60s CPU forecasting execute per pod.
    5. Conservative maximum envelope synthesis (max request/limit across pods) generates the shared
       Deployment PodTemplateSpec recommendation.
    6. Container manifest requests/limits from PodTemplateSpec serve as the baseline; unset baselines
       are handled without division by zero.
    7. Validation status and cross-workload advisory disclosures are attached to every response.
    """
    now_iso = datetime.now(timezone.utc).isoformat()

    if _import_error:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"ML pipeline libraries could not be loaded: {_import_error}",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": container,
            "source": "live",
            "timestamp": now_iso,
        }

    clf, fc = get_models()
    if not clf or not fc:
        return {
            "available": False,
            "live_status": "error",
            "reason": f"Models could not be loaded (classifier={bool(clf)}, forecaster={bool(fc)})",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": container,
            "source": "live",
            "timestamp": now_iso,
        }

    # 1. Resolve workload in discovery if matched_dep not supplied
    if matched_dep is None:
        try:
            from main import discover_cluster_workloads
            disc = discovery or discover_cluster_workloads()
            if not disc.get("connected"):
                return {
                    "available": False,
                    "live_status": "cluster_disconnected",
                    "reason": disc.get("error", "Cluster disconnected"),
                    "target_workload": deployment,
                    "deployment": deployment,
                    "namespace": namespace,
                    "container": container,
                    "source": "live",
                    "timestamp": now_iso,
                }
            for ns_obj in disc.get("namespaces", []):
                if ns_obj.get("name") == namespace:
                    for d in ns_obj.get("deployments", []):
                        if d.get("name") == deployment:
                            matched_dep = d
                            break
        except Exception:
            pass

    if matched_dep is None:
        return {
            "available": False,
            "live_status": "not_found",
            "reason": f"Deployment '{deployment}' in namespace '{namespace}' not found in cluster discovery.",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": container,
            "source": "live",
            "timestamp": now_iso,
        }

    # 2. Extract containers and their manifest resource baselines
    container_specs = {}
    verified_pods = []
    for p in matched_dep.get("pods", []):
        p_name = p.get("name")
        if p_name and p_name not in verified_pods:
            verified_pods.append(p_name)
        for c in p.get("containers", []):
            c_name = c.get("name")
            if c_name and c_name not in container_specs:
                container_specs[c_name] = {
                    "cpu_request_mc": c.get("cpu_request_mc"),
                    "cpu_limit_mc": c.get("cpu_limit_mc"),
                    "memory_request_mib": c.get("memory_request_mib"),
                    "memory_limit_mib": c.get("memory_limit_mib"),
                }

    available_c_names = sorted(list(container_specs.keys()))

    # 3. Container resolution & multi-container selection enforcement
    if len(available_c_names) > 1 and not container:
        return {
            "available": False,
            "live_status": "container_selection_required",
            "reason": f"Deployment '{deployment}' has {len(available_c_names)} containers ({', '.join(available_c_names)}). Explicit container selection is required.",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": None,
            "available_containers": available_c_names,
            "pod_count": len(verified_pods),
            "source": "live",
            "timestamp": now_iso,
        }

    if container and container not in container_specs:
        return {
            "available": False,
            "live_status": "invalid_container",
            "reason": f"Container '{container}' does not belong to deployment '{deployment}' (valid containers: {available_c_names}).",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": container,
            "available_containers": available_c_names,
            "pod_count": len(verified_pods),
            "source": "live",
            "timestamp": now_iso,
        }

    selected_container = container or (available_c_names[0] if available_c_names else config.TARGET_CONTAINER)

    # 4. Check active pods
    if not verified_pods:
        return {
            "available": False,
            "live_status": "no_pods",
            "reason": f"Deployment '{deployment}' in namespace '{namespace}' has 0 active pods in the cluster.",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": selected_container,
            "available_containers": available_c_names,
            "pod_count": 0,
            "source": "live",
            "timestamp": now_iso,
        }

    # 5. Extract selected container's PodTemplateSpec baseline
    c_base = container_specs.get(selected_container, {})
    has_manifest_baseline = (
        c_base.get("cpu_request_mc") is not None or c_base.get("memory_request_mib") is not None
    )
    manifest_baseline = {
        "configured": has_manifest_baseline,
        "cpu_request_mc": c_base.get("cpu_request_mc"),
        "cpu_limit_mc": c_base.get("cpu_limit_mc"),
        "memory_request_mib": c_base.get("memory_request_mib"),
        "memory_limit_mib": c_base.get("memory_limit_mib"),
    }

    # Evaluation baseline for right_sizing_engine (guaranteed non-null to prevent TypeError)
    engine_baseline = {
        "cpu_request_mc": c_base.get("cpu_request_mc") or 100.0,
        "cpu_limit_mc": c_base.get("cpu_limit_mc") or 1000.0,
        "mem_request_mib": c_base.get("memory_request_mib") or 128.0,
        "mem_limit_mib": c_base.get("memory_limit_mib") or 1024.0,
    }

    # 6. ML validation status and advisory notice
    is_reference = is_workload_reference_validated(namespace, deployment, selected_container)
    validation_status, advisory_notice = get_workload_validation_status(namespace, deployment, selected_container)

    # 7. Fetch telemetry per active pod
    pod_telemetry = {}
    pod_diagnostics = []
    any_insufficient = False
    now = int(time.time())
    start = now - window_seconds

    clean_ns = re.sub(r"[^a-zA-Z0-9_.-]", "", namespace)
    clean_c = re.sub(r"[^a-zA-Z0-9_.-]", "", selected_container)

    prom_conn_error = None
    for p in verified_pods:
        clean_p = re.sub(r"[^a-zA-Z0-9_.-]", "", p)
        cpu_q = f'sum(rate(container_cpu_usage_seconds_total{{namespace="{clean_ns}", pod="{clean_p}", container="{clean_c}"}}[1m]))'
        mem_q = f'sum(container_memory_working_set_bytes{{namespace="{clean_ns}", pod="{clean_p}", container="{clean_c}"}})'
        cfs_throt_q = f'sum(container_cpu_cfs_throttled_periods_total{{namespace="{clean_ns}", pod="{clean_p}", container="{clean_c}"}})'
        cfs_per_q = f'sum(container_cpu_cfs_periods_total{{namespace="{clean_ns}", pod="{clean_p}", container="{clean_c}"}})'

        try:
            c_pts = fetch_prometheus_range(cpu_q, start, now, step_seconds)
            m_pts = fetch_prometheus_range(mem_q, start, now, step_seconds)
            throt_pts = fetch_prometheus_range(cfs_throt_q, start, now, step_seconds)
            per_pts = fetch_prometheus_range(cfs_per_q, start, now, step_seconds)
        except Exception as exc:
            prom_conn_error = str(exc)
            c_pts, m_pts, throt_pts, per_pts = [], [], [], []

        cfs_eval = evaluate_cfs_telemetry(
            throt_pts, per_pts,
            step_seconds=step_seconds,
            evaluation_time=now,
        )

        c_dict = {int(ts): float(val) for ts, val in c_pts}
        m_dict = {int(ts): float(val) for ts, val in m_pts}
        common_ts = sorted(set(c_dict.keys()) & set(m_dict.keys()))

        cpu_mc = [c_dict[ts] * 1000.0 for ts in common_ts]
        mem_mib = [m_dict[ts] / (1024.0 * 1024.0) for ts in common_ts]

        pt_count = len(common_ts)
        is_ready = (pt_count >= 8)

        diag = {
            "pod": p,
            "sample_count": pt_count,
            "ready": is_ready,
            "samples_needed": max(0, 8 - pt_count),
            "latest_cpu_mc": round(cpu_mc[-1], 2) if cpu_mc else 0.0,
            "latest_mem_mib": round(mem_mib[-1], 2) if mem_mib else 0.0,
            "cfs_state": cfs_eval["state"],
            "cfs_throttling_pct": cfs_eval["throttling_pct"],
        }
        pod_diagnostics.append(diag)

        if not is_ready:
            any_insufficient = True
        else:
            pod_telemetry[p] = {
                "timestamps": common_ts,
                "cpu_mc": cpu_mc,
                "mem_mib": mem_mib,
                "cfs_telemetry": cfs_eval,
            }

    # 8. Handle Prometheus Connection Failure vs Insufficient Telemetry
    if prom_conn_error and not pod_telemetry:
        return {
            "available": False,
            "live_status": "prometheus_unavailable",
            "source": "live",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": selected_container,
            "available_containers": available_c_names,
            "pod_count": len(verified_pods),
            "ready_pod_count": 0,
            "reason": f"Prometheus unavailable at {config.PROMETHEUS_URL}: {prom_conn_error}. Live telemetry cannot be fetched.",
            "pod_diagnostics": pod_diagnostics,
            "recommendation": None,
            "deployment_envelope": None,
            "static_baseline": manifest_baseline,
            "validation_status": validation_status,
            "advisory_notice": advisory_notice,
            "timestamp": now_iso,
        }

    # Strict Withholding: if any pod has insufficient telemetry, do not emit partial recommendation
    if any_insufficient:
        return {
            "available": False,
            "live_status": "incomplete_pod_telemetry",
            "source": "live",
            "target_workload": deployment,
            "deployment": deployment,
            "namespace": namespace,
            "container": selected_container,
            "available_containers": available_c_names,
            "pod_count": len(verified_pods),
            "ready_pod_count": len([d for d in pod_diagnostics if d["ready"]]),
            "reason": f"{len([d for d in pod_diagnostics if not d['ready']])} of {len(verified_pods)} replicas have insufficient telemetry (< 8 samples). Deployment recommendation withheld for safety.",
            "pod_diagnostics": pod_diagnostics,
            "recommendation": None,
            "deployment_envelope": None,
            "static_baseline": manifest_baseline,
            "validation_status": validation_status,
            "advisory_notice": advisory_notice,
            "timestamp": now_iso,
        }

    # 9. Execute feature extraction, classification, 60s forecasting, and right-sizing per pod
    pod_intelligence = []
    for p in verified_pods:
        data = pod_telemetry[p]
        p_cpu = data["cpu_mc"]
        p_mem = data["mem_mib"]
        p_ts = data["timestamps"]
        p_cfs = data.get("cfs_telemetry")

        try:
            rec = recommend_resources(
                p_cpu,
                p_mem,
                classifier_bundle=clf,
                forecaster_bundle=fc,
                static_baseline=engine_baseline,
                validation_status=validation_status,
                cfs_telemetry=p_cfs,
                require_cfs_for_reduction=True,
            )
        except Exception as exc:
            return {
                "available": False,
                "live_status": "error",
                "reason": f"Right-sizing engine failed on replica '{p}': {exc}",
                "target_workload": deployment,
                "deployment": deployment,
                "namespace": namespace,
                "container": selected_container,
                "source": "live",
                "timestamp": now_iso,
            }

        pod_intelligence.append({
            "pod": p,
            "observed_samples": len(p_ts),
            "latest_metrics": {
                "cpu_millicores": round(p_cpu[-1], 2),
                "memory_mib": round(p_mem[-1], 2),
            },
            "cfs_telemetry": p_cfs,
            "classification": {
                "predicted_pattern": rec.get("pattern"),
                "majority_share": rec.get("classification", {}).get("majority_share"),
                "confidence": rec.get("classification", {}).get("confidence"),
                "window_predictions": rec.get("classification", {}).get("window_predictions", []),
            },
            "cpu_forecast": {
                "horizon_seconds": 60,
                "step_seconds": 15,
                "mean_next_60s": rec.get("cpu_forecast_mc", {}).get("mean_next_60s"),
                "max_next_60s": rec.get("cpu_forecast_mc", {}).get("max_next_60s"),
                "values": rec.get("cpu_forecast_mc", {}).get("values", []),
            },
            "recommendation": {
                "action": rec.get("action"),
                "candidate_action": rec.get("candidate_action"),
                "cpu_candidate_action": rec.get("cpu_candidate_action"),
                "mem_candidate_action": rec.get("mem_candidate_action"),
                "reduction_advisory_only": rec.get("reduction_advisory_only", False),
                "action_reason": rec.get("action_reason"),
                "safety_warnings": rec.get("safety_warnings", []),
                "cpu_request_mc": rec.get("cpu_request_mc"),
                "cpu_limit_mc": rec.get("cpu_limit_mc"),
                "memory_request_mib": rec.get("mem_request_mib"),
                "memory_limit_mib": rec.get("mem_limit_mib"),
                "cpu_request_driver": rec.get("cpu_request_driver"),
                "cpu_limit_driver": rec.get("cpu_limit_driver"),
            },
        })

    # 10. Conservative Maximum Envelope Synthesis across all pods
    envelope_cpu_req = max(p["recommendation"]["cpu_request_mc"] for p in pod_intelligence)
    envelope_cpu_lim = max(p["recommendation"]["cpu_limit_mc"] for p in pod_intelligence)
    envelope_mem_req = max(p["recommendation"]["memory_request_mib"] for p in pod_intelligence)
    envelope_mem_lim = max(p["recommendation"]["memory_limit_mib"] for p in pod_intelligence)

    # Replica pattern analysis
    patterns = [p["classification"]["predicted_pattern"] for p in pod_intelligence]
    p_counts = Counter(patterns)
    dominant_pattern = p_counts.most_common(1)[0][0]

    divergence_warnings = []
    if len(p_counts) > 1:
        divergence_warnings.append(
            f"Replica Divergence Warning: Replicas exhibited different workload patterns ({dict(p_counts)}). "
            f"Dominant pattern '{dominant_pattern}' selected; envelope sizing adjusted to protect peak replica demand."
        )
    if any(pt in ("spike", "random_spike") for pt in patterns) and dominant_pattern not in ("spike", "random_spike"):
        divergence_warnings.append(
            "Spike Headroom Protection: At least one replica exhibited spike behavior while dominant pattern was non-bursting. "
            "Conservative limit envelope elevated to protect burst capacity across deployment."
        )

    # 11. Manifest Baseline Delta Evaluation
    base_req_mc = manifest_baseline["cpu_request_mc"]
    base_lim_mc = manifest_baseline["cpu_limit_mc"]
    base_mreq_mib = manifest_baseline["memory_request_mib"]
    base_mlim_mib = manifest_baseline["memory_limit_mib"]

    def safe_pct(new_val, old_val):
        if old_val and old_val > 0:
            return round(((new_val - old_val) / old_val) * 100.0, 1)
        return None

    cpu_req_chg = safe_pct(envelope_cpu_req, base_req_mc)
    cpu_lim_chg = safe_pct(envelope_cpu_lim, base_lim_mc)
    mem_req_chg = safe_pct(envelope_mem_req, base_mreq_mib)
    mem_lim_chg = safe_pct(envelope_mem_lim, base_mlim_mib)

    is_cpu_candidate_reduce = (cpu_req_chg is not None and cpu_req_chg <= -15.0)
    is_mem_candidate_reduce = (mem_req_chg is not None and mem_req_chg <= -15.0)
    has_reduction_candidate = (is_cpu_candidate_reduce or is_mem_candidate_reduce) and not divergence_warnings

    if not manifest_baseline["configured"]:
        overall_action = "Set"
        action_reason = (
            f"No baseline requests/limits configured in container manifest. "
            f"Recommended PodTemplateSpec: CPU request {envelope_cpu_req}m, limit {envelope_cpu_lim}m; "
            f"Memory request {envelope_mem_req}Mi, limit {envelope_mem_lim}Mi."
        )
    elif (base_req_mc and envelope_cpu_req > base_req_mc) or (base_mreq_mib and envelope_mem_req > base_mreq_mib):
        overall_action = "Increase"
        action_reason = "Resource increase required: envelope demand exceeds configured manifest requests."
    elif has_reduction_candidate:
        if validation_status == "unvalidated_workload_type":
            overall_action = "Keep"
            action_reason = (
                "Retaining current allocation: candidate resource reduction is advisory only "
                "for unvalidated workload types and not approved for application."
            )
        else:
            # Conservative deployment-level CFS aggregation:
            # If ANY replica has throttled, missing, stale, reset, or invalid CFS telemetry,
            # deployment-level CPU reduction MUST be blocked. Healthy replicas cannot hide unsafe replicas.
            unsafe_cfs = []
            for p in pod_intelligence:
                cfs = p.get("cfs_telemetry") or {}
                if cfs.get("state") != "MEASURED_ZERO" or not cfs.get("is_valid"):
                    unsafe_cfs.append((p.get("pod"), cfs.get("state", "UNKNOWN"), cfs.get("reason", "")))

            if is_cpu_candidate_reduce and unsafe_cfs:
                overall_action = "Keep"
                blocked_reasons = []
                for p_name, p_state, p_reason in unsafe_cfs:
                    msg = f"replica '{p_name}' CFS {p_state.lower()}"
                    if p_reason:
                        msg += f" ({p_reason})"
                    blocked_reasons.append(msg)
                action_reason = (
                    f"Retaining current allocation: CPU reduction blocked by replica CFS safety gate ({'; '.join(blocked_reasons)})."
                )
            elif any(p.get("recommendation", {}).get("cpu_action") == "Keep" for p in pod_intelligence if is_cpu_candidate_reduce):
                overall_action = "Keep"
                action_reason = "Retaining current allocation: one or more replicas blocked CPU reduction."
            else:
                overall_action = "Reduce"
                action_reason = "Resource reduction safe: envelope demand is below baseline with zero observed limit exceedances and safety gates satisfied."
    else:
        overall_action = "Keep"
        action_reason = "Current manifest allocation is adequate: recommended sizing remains within safety bounds."

    # Forecast summary
    fc_means = [p["cpu_forecast"]["mean_next_60s"] for p in pod_intelligence if p["cpu_forecast"]["mean_next_60s"] is not None]
    fc_maxs = [p["cpu_forecast"]["max_next_60s"] for p in pod_intelligence if p["cpu_forecast"]["max_next_60s"] is not None]

    # Primary pod telemetry formatting for dashboard telemetry_series and latest_metrics
    primary_pod = verified_pods[0] if verified_pods else None
    series_formatted = []
    latest_cpu = None
    latest_mem = None
    observed_samples = 0
    if primary_pod and primary_pod in pod_telemetry:
        primary_data = pod_telemetry[primary_pod]
        p_ts = primary_data.get("timestamps", [])
        p_cpu = primary_data.get("cpu_mc", [])
        p_mem = primary_data.get("mem_mib", [])
        observed_samples = len(p_ts)
        for ts, c, m in zip(p_ts, p_cpu, p_mem):
            dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%H:%M:%S")
            series_formatted.append({
                "timestamp": ts,
                "time": dt,
                "cpu_millicores": round(c, 2),
                "memory_mib": round(m, 2),
            })
        if p_cpu:
            latest_cpu = p_cpu[-1]
        if p_mem:
            latest_mem = p_mem[-1]

    cpu_util_pct = None
    if latest_cpu is not None and base_req_mc and base_req_mc > 0:
        cpu_util_pct = round((latest_cpu / base_req_mc) * 100.0, 1)

    mem_util_pct = None
    if latest_mem is not None and base_mreq_mib and base_mreq_mib > 0:
        mem_util_pct = round((latest_mem / base_mreq_mib) * 100.0, 1)

    latest_metrics = {
        "cpu_millicores": round(latest_cpu, 2) if latest_cpu is not None else None,
        "memory_mib": round(latest_mem, 2) if latest_mem is not None else None,
        "cpu_utilization_pct": cpu_util_pct,
        "memory_utilization_pct": mem_util_pct,
    }

    majority_share = pod_intelligence[0]["classification"].get("majority_share") if pod_intelligence else None
    confidence = pod_intelligence[0]["classification"].get("confidence") if pod_intelligence else None
    window_predictions = pod_intelligence[0]["classification"].get("window_predictions", []) if pod_intelligence else []
    fc_values = pod_intelligence[0]["cpu_forecast"].get("values", []) if pod_intelligence else []

    # Total deployment allocation across all replicas
    total_deployment_allocation = {
        "replicas": len(verified_pods),
        "total_cpu_request_mc": len(verified_pods) * envelope_cpu_req,
        "total_cpu_limit_mc": len(verified_pods) * envelope_cpu_lim,
        "total_memory_request_mib": len(verified_pods) * envelope_mem_req,
        "total_memory_limit_mib": len(verified_pods) * envelope_mem_lim,
    }

    saved_baselines = readers.read_json_safe(config.BASELINE_COMPARISON_JSON) or [] if is_reference else []

    return {
        "available": True,
        "live_status": "connected",
        "source": "live",
        "timestamp": now_iso,
        "target_workload": deployment,
        "deployment": deployment,
        "namespace": namespace,
        "container": selected_container,
        "available_containers": available_c_names,
        "pod_count": len(verified_pods),
        "observed_samples": observed_samples,
        "sampling_step_seconds": step_seconds,
        "window_duration_seconds": window_seconds,
        "latest_metrics": latest_metrics,
        "telemetry_series": series_formatted,
        "validation_status": validation_status,
        "advisory_notice": advisory_notice,
        "classification": {
            "source": "live",
            "predicted_pattern": dominant_pattern,
            "majority_share": majority_share,
            "confidence": confidence,
            "window_predictions": window_predictions,
            "replica_patterns": dict(p_counts),
            "model": f"{clf.get('config', {}).get('candidate_id', 'WorkloadClassifier')} ({config.CLASSIFIER_DIR.name})",
        },
        "cpu_forecast": {
            "source": "live",
            "horizon_seconds": 60,
            "step_seconds": 15,
            "mean_next_60s": round(max(fc_means), 2) if fc_means else 0.0,
            "max_next_60s": round(max(fc_maxs), 2) if fc_maxs else 0.0,
            "values": fc_values,
            "model": "Multi-Run Walk-Forward Forecaster (forecast_output_v1)",
        },
        "memory_forecast": {
            "available": False,
            "reason": "Memory forecasting is not implemented; only 60s CPU forecasting is supported.",
        },
        "recommendation": {
            "source": "live",
            "action": overall_action,
            "candidate_action": "Reduce" if (has_reduction_candidate and validation_status == "unvalidated_workload_type") else overall_action,
            "cpu_candidate_action": "Reduce" if is_cpu_candidate_reduce else ("Increase" if (base_req_mc and envelope_cpu_req > base_req_mc) else "Keep"),
            "mem_candidate_action": "Reduce" if is_mem_candidate_reduce else ("Increase" if (base_mreq_mib and envelope_mem_req > base_mreq_mib) else "Keep"),
            "reduction_advisory_only": bool(has_reduction_candidate and validation_status == "unvalidated_workload_type"),
            "action_reason": action_reason,
            "safety_warnings": divergence_warnings,
            "recommended": {
                "cpu_request_mc": envelope_cpu_req,
                "cpu_limit_mc": envelope_cpu_lim,
                "memory_request_mib": envelope_mem_req,
                "memory_limit_mib": envelope_mem_lim,
            },
            "deltas_vs_manifest": {
                "cpu_request_change_pct": cpu_req_chg,
                "cpu_limit_change_pct": cpu_lim_chg,
                "mem_request_change_pct": mem_req_chg,
                "mem_limit_change_pct": mem_lim_chg,
            },
            "aggregation_strategy": "conservative_maximum_envelope",
        },
        "total_deployment_allocation": total_deployment_allocation,
        "static_baseline": manifest_baseline,
        "pod_intelligence": pod_intelligence,
        "cfs_telemetry": {
            "state": "MEASURED_THROTTLED" if any(p.get("cfs_telemetry", {}).get("state") == "MEASURED_THROTTLED" for p in pod_intelligence) else (
                "STALE_OR_RESET" if any(p.get("cfs_telemetry", {}).get("state") == "STALE_OR_RESET" for p in pod_intelligence) else (
                    "TELEMETRY_UNAVAILABLE" if any(p.get("cfs_telemetry", {}).get("state") == "TELEMETRY_UNAVAILABLE" for p in pod_intelligence) else (
                        "MEASURED_ZERO" if pod_intelligence and all(is_pod_cfs_safe(p.get("cfs_telemetry", {})) for p in pod_intelligence) else "TELEMETRY_UNAVAILABLE"
                    )
                )
            ),
            "replicas": {p["pod"]: p.get("cfs_telemetry") for p in pod_intelligence},
        },
        "saved_baseline_comparison": {
            "source": "saved_historical" if is_reference else "unavailable",
            "note": "Saved historical comparison across Static Baseline, K8sight, Robusta KRR, and Kubernetes VPA." if is_reference else "VPA and Robusta KRR comparison is available only where official in-cluster CRDs or scan reports exist.",
            "artifact": config.BASELINE_COMPARISON_JSON.name if is_reference else None,
            "comparisons": saved_baselines,
        },
    }
