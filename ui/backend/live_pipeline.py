"""
K8sight backend - live_pipeline.py

Connects live Prometheus measurements from the PHP-Apache workload (container 'hpa-example')
to the trained classifier, CPU forecaster, and right-sizing engine.

Preserves offline pipelines and clearly labels live vs historical sources.
"""

import sys
import time
import json
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import config
import readers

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
    with urllib.request.urlopen(req, timeout=5) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Prometheus returned status {resp.status}")
        data = json.loads(resp.read().decode())
        if data.get("status") != "success":
            raise RuntimeError(f"Prometheus query error: {data.get('error', 'unknown')}")
        results = data.get("data", {}).get("result", [])
        if not results:
            return []
        return results[0].get("values", [])


def fetch_live_telemetry(window_seconds: int = 600, step_seconds: int = 15):
    """
    Fetches aligned CPU millicores and memory MiB from Prometheus for container 'hpa-example'.
    """
    now = int(time.time())
    start = now - window_seconds
    container = config.TARGET_CONTAINER

    cpu_query = f'rate(container_cpu_usage_seconds_total{{container="{container}"}}[1m])'
    mem_query = f'container_memory_working_set_bytes{{container="{container}"}}'

    try:
        cpu_pts = fetch_prometheus_range(cpu_query, start, now, step_seconds)
        mem_pts = fetch_prometheus_range(mem_query, start, now, step_seconds)
    except Exception as exc:
        return {"success": False, "error": f"Failed to connect to Prometheus at {config.PROMETHEUS_URL}: {exc}"}

    if not cpu_pts or not mem_pts:
        return {
            "success": False,
            "error": f"No telemetry returned from Prometheus for container '{container}'. Pod may be initializing or Prometheus scrape interval pending.",
        }

    cpu_dict = {int(ts): float(val) for ts, val in cpu_pts}
    mem_dict = {int(ts): float(val) for ts, val in mem_pts}
    common_ts = sorted(set(cpu_dict.keys()) & set(mem_dict.keys()))

    if not common_ts:
        return {
            "success": False,
            "error": "No common aligned timestamps found between CPU and memory telemetry.",
        }

    # Convert units: rate is in cores -> millicores (* 1000); memory is in bytes -> MiB (/ 1024^2)
    cpu_mc = [cpu_dict[ts] * 1000.0 for ts in common_ts]
    mem_mib = [mem_dict[ts] / (1024.0 * 1024.0) for ts in common_ts]

    return {
        "success": True,
        "timestamps": common_ts,
        "cpu_mc": cpu_mc,
        "mem_mib": mem_mib,
        "count": len(common_ts),
    }


def get_live_intelligence(baseline_config: dict = None):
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

    telemetry = fetch_live_telemetry(window_seconds=600, step_seconds=15)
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

    try:
        rec = recommend_resources(
            cpu_mc,
            mem_mib,
            classifier_bundle=clf,
            forecaster_bundle=fc,
            static_baseline=baseline_payload,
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
            "model": "Multi-Run Logistic Regression (classifier_output_v1)",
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
        "saved_baseline_comparison": {
            "source": "saved_historical",
            "note": "Saved historical comparison across Static Baseline, K8sight, Robusta KRR, and Kubernetes VPA. Never labeled as live.",
            "artifact": config.BASELINE_COMPARISON_JSON.name,
            "comparisons": saved_baselines,
        },
    }
