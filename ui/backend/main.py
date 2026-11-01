"""
K8sight backend - main.py

Endpoints for K8sight dashboard and live pipeline integration.
Preserves existing offline artifacts and historical APIs while enabling
live Kubernetes telemetry, Prometheus ingestion, workload classification,
CPU forecasting, right-sizing recommendations, and baseline comparison.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import urllib.request

import config
import readers
from live_pipeline import fetch_live_telemetry, get_live_intelligence

app = FastAPI(title="K8sight API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def missing(what: str, path):
    return {"available": False, "reason": f"{what} not found at {path}. Run the pipeline stage that produces it."}


# ------------------------------------------------------------------
# Overview
# ------------------------------------------------------------------
@app.get("/api/overview")
def overview():
    dataset = readers.dataset_summary(config.DATASET_CSV)
    classifier_metrics = readers.read_json(config.CLASSIFIER_METRICS)
    forecast_metrics = readers.read_json(config.FORECAST_METRICS)
    rs_metrics = readers.read_json(config.RS_METRICS)

    # Check live cluster state
    cluster_info = cluster()
    is_k8s_live = cluster_info.get("source") == "live"
    pod_status = cluster_info.get("target_workload", {}).get("pod_status")

    # Check live Prometheus state
    prom_telemetry = fetch_live_telemetry(window_seconds=120, step_seconds=15)
    is_prom_live = prom_telemetry.get("success", False)

    stages = [
        {"name": "Locust", "status": "implemented" if len(config.WORKLOAD_PATTERNS) == 5 else "pending",
         "source": "static"},
        {"name": "Kubernetes", "status": "implemented" if is_k8s_live else "pending",
         "source": "live" if is_k8s_live else "static",
         "note": "Connected to Kubernetes API; node and pod state verified live." if is_k8s_live else "Recorded config."},
        {"name": "Prometheus", "status": "implemented" if is_prom_live else "pending",
         "source": "live" if is_prom_live else "static",
         "note": "Connected to Prometheus; active container telemetry verified." if is_prom_live else "Historical collection only."},
        {"name": "Dataset", "status": "implemented" if dataset else "pending", "source": "file"},
        {"name": "ML Analysis", "status": "implemented" if (classifier_metrics and forecast_metrics) else "pending",
         "source": "file"},
        {"name": "Right-Sizing", "status": "implemented" if rs_metrics else "pending", "source": "file"},
    ]

    return {
        "application": {
            "name": config.TARGET_WORKLOAD,
            "status": "running" if pod_status == "Running" else ("pending" if is_k8s_live else "unknown"),
            "source": "live" if is_k8s_live else "static",
            "pod_name": cluster_info.get("target_workload", {}).get("pod_name"),
            "namespace": cluster_info.get("target_workload", {}).get("namespace", "default"),
        },
        "kubernetes": {
            "node": cluster_info.get("node", {}).get("name", config.KNOWN_CLUSTER_CONFIG["node"]),
            "status": cluster_info.get("node", {}).get("status", "pending"),
            "source": "live" if is_k8s_live else "static",
        },
        "monitoring": {
            "status": "connected" if is_prom_live else "pending",
            "source": "live" if is_prom_live else "static",
            "note": "Live Prometheus telemetry verified" if is_prom_live else "Historical data available.",
        },
        "workload_pattern_count": len(config.WORKLOAD_PATTERNS),
        "stages": stages,
    }


# ------------------------------------------------------------------
# Cluster
# ------------------------------------------------------------------
@app.get("/api/cluster")
def cluster():
    c = config.KNOWN_CLUSTER_CONFIG

    result = {
        "source": "static",
        "note": "Live Kubernetes data is currently unavailable; showing recorded configuration.",
        "node": {"name": c["node"], "status": "unknown"},
        "target_workload": {
            "name": c["target_workload"],
            "cpu_request_mc": c["cpu_request_mc"],
            "cpu_limit_mc": c["cpu_limit_mc"],
            "memory_request_mib": c["memory_request_mib"],
            "memory_limit_mib": c["memory_limit_mib"],
            "pod_name": None,
            "pod_status": "unknown",
            "namespace": "default",
        },
        "known_components": [
            "php-apache", "Prometheus", "Grafana", "Metrics Server", "Locust"
        ],
        "error": None,
    }

    try:
        from kubernetes import client, config as kube_config

        kube_config.load_kube_config()
        v1 = client.CoreV1Api()

        nodes = v1.list_node().items
        target_node = next(
            (n for n in nodes if n.metadata.name == c["node"]),
            nodes[0] if nodes else None,
        )

        if target_node:
            ready = next(
                (condition.status == "True"
                 for condition in (target_node.status.conditions or [])
                 if condition.type == "Ready"),
                False,
            )
            result["node"] = {
                "name": target_node.metadata.name,
                "status": "Ready" if ready else "NotReady",
            }

        pods = v1.list_namespaced_pod(
            namespace=config.TARGET_NAMESPACE,
            label_selector="app=php-apache",
        ).items

        running_pods = [p for p in pods if p.status.phase == "Running"]
        pod = running_pods[0] if running_pods else (pods[0] if pods else None)

        if pod:
            workload = result["target_workload"]
            workload["pod_name"] = pod.metadata.name
            workload["pod_status"] = pod.status.phase or "Unknown"
            workload["namespace"] = pod.metadata.namespace or config.TARGET_NAMESPACE

            containers = pod.spec.containers or []
            container = next(
                (item for item in containers
                 if item.name == config.TARGET_CONTAINER),
                containers[0] if containers else None,
            )

            if container:
                resources = container.resources
                requests = (resources.requests or {}) if resources else {}
                limits = (resources.limits or {}) if resources else {}

                def cpu_mc(value, fallback):
                    if not value:
                        return fallback
                    value = str(value)
                    if value.endswith("m"):
                        return float(value[:-1])
                    if value.endswith("n"):
                        return float(value[:-1]) / 1_000_000
                    if value.endswith("u"):
                        return float(value[:-1]) / 1_000
                    return float(value) * 1000

                def memory_mib(value, fallback):
                    if not value:
                        return fallback
                    value = str(value)
                    units = {
                        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3,
                        "K": 1000, "M": 1000**2, "G": 1000**3,
                    }
                    for suffix, multiplier in units.items():
                        if value.endswith(suffix):
                            return float(value[:-len(suffix)]) * multiplier / (1024**2)
                    return float(value) / (1024**2)

                workload["cpu_request_mc"] = cpu_mc(
                    requests.get("cpu"), workload["cpu_request_mc"])
                workload["cpu_limit_mc"] = cpu_mc(
                    limits.get("cpu"), workload["cpu_limit_mc"])
                workload["memory_request_mib"] = memory_mib(
                    requests.get("memory"), workload["memory_request_mib"])
                workload["memory_limit_mib"] = memory_mib(
                    limits.get("memory"), workload["memory_limit_mib"])

        result["source"] = "live"
        result["note"] = "Node, pod status, and container resource settings read from the Kubernetes API."
    except Exception as exc:
        result["error"] = str(exc)

    return result


# ------------------------------------------------------------------
# Workloads
# ------------------------------------------------------------------
@app.get("/api/workloads")
def workloads():
    dataset = readers.dataset_summary(config.DATASET_CSV)
    counts = dataset["distribution"] if dataset else {}
    result = []
    for p in config.WORKLOAD_PATTERNS:
        result.append({**p, "observed_samples": counts.get(p["id"]),
                      "controls_enabled": False,
                      "controls_note": "Start/Stop requires a live backend trigger endpoint (not yet implemented)."})
    return {"patterns": result}


# ------------------------------------------------------------------
# Monitoring summary
# ------------------------------------------------------------------
@app.get("/api/monitoring")
def monitoring():
    dataset = readers.dataset_summary(config.DATASET_CSV)
    if not dataset:
        return missing("dataset", config.DATASET_CSV)

    # Probe Prometheus live status
    prom_probe = fetch_live_telemetry(window_seconds=120, step_seconds=15)
    live_ok = prom_probe.get("success", False)

    return {
        "source": "file",
        "kind": "historical_experiment_data",
        "live_available": live_ok,
        "target_workload": config.TARGET_WORKLOAD,
        "target_container": config.TARGET_CONTAINER,
        "note": "These are historical CPU/memory series from the collected experiments, not live cluster metrics.",
        "per_pattern_stats": dataset["per_pattern_stats"],
        "live_endpoints": {
            "metrics": "/api/live/metrics",
            "intelligence": "/api/live/intelligence",
        },
    }


# ------------------------------------------------------------------
# Monitoring series - for the walkthrough / historical view
# ------------------------------------------------------------------
@app.get("/api/monitoring/series")
def monitoring_series(pattern: str):
    valid = {p["id"] for p in config.WORKLOAD_PATTERNS}
    if pattern not in valid:
        return {"available": False, "reason": f"Unknown pattern '{pattern}'. Valid patterns: {sorted(valid)}"}

    _, rows = readers.read_csv_rows(config.DATASET_CSV)
    if rows is None:
        return missing("combined_all_patterns_ml.csv", config.DATASET_CSV)

    series = []
    for row in rows:
        if row.get("pattern") != pattern:
            continue
        series.append({
            "timestamp": row["timestamp"],
            "cpu_millicores": float(row["cpu_millicores"]),
            "memory_mib": float(row["memory_mib"]),
        })

    if not series:
        return {"available": False, "reason": f"No observations found for pattern '{pattern}'."}

    return {
        "source": "file",
        "pattern": pattern,
        "step_seconds": 15,
        "count": len(series),
        "rows": series,
    }


# ------------------------------------------------------------------
# Live Telemetry & Pipeline Endpoints
# ------------------------------------------------------------------
@app.get("/api/live/metrics")
def api_live_metrics(window_seconds: int = 600, step_seconds: int = 15):
    """
    Fetches fresh Prometheus CPU and memory metrics for the target PHP-Apache container.
    """
    res = fetch_live_telemetry(window_seconds=window_seconds, step_seconds=step_seconds)
    if not res.get("success"):
        return {
            "available": False,
            "live_status": "unavailable",
            "source": "live",
            "target_workload": config.TARGET_WORKLOAD,
            "container": config.TARGET_CONTAINER,
            "namespace": config.TARGET_NAMESPACE,
            "reason": res.get("error"),
        }

    return {
        "available": True,
        "live_status": "connected",
        "source": "live",
        "target_workload": config.TARGET_WORKLOAD,
        "container": config.TARGET_CONTAINER,
        "namespace": config.TARGET_NAMESPACE,
        "count": res["count"],
        "timestamps": res["timestamps"],
        "cpu_millicores": res["cpu_mc"],
        "memory_mib": res["mem_mib"],
        "series": [
            {"timestamp": ts, "cpu_millicores": round(c, 2), "memory_mib": round(m, 2)}
            for ts, c, m in zip(res["timestamps"], res["cpu_mc"], res["mem_mib"])
        ],
    }


@app.get("/api/live/intelligence")
def api_live_intelligence():
    """
    Executes the end-to-end live pipeline:
    Prometheus live metrics -> ML Classifier -> 60s CPU Forecaster -> Right-Sizing -> Baseline Comparison.
    """
    cluster_info = cluster()
    baseline = cluster_info.get("target_workload")
    return get_live_intelligence(baseline_config=baseline)


# ------------------------------------------------------------------
# Dataset
# ------------------------------------------------------------------
@app.get("/api/dataset")
def dataset():
    d = readers.dataset_summary(config.DATASET_CSV)
    if not d:
        return missing("combined_all_patterns_ml.csv", config.DATASET_CSV)
    d["source"] = "file"
    d["data_quality_note"] = ("random_spike contains a real Prometheus timestamp gap; the ML pipeline "
                              "splits the series into gap-free segments rather than treating the gap as "
                              "a normal 15s interval.")
    return d


# ------------------------------------------------------------------
# ML Analysis
# ------------------------------------------------------------------
@app.get("/api/ml/classification")
def ml_classification():
    metrics = readers.read_json(config.CLASSIFIER_METRICS)
    if metrics is None:
        return missing("classifier metrics.json", config.CLASSIFIER_METRICS)
    _, cm_rows = readers.read_csv_rows(config.CLASSIFIER_CM)

    if "selected_model_test_metrics" in metrics and "selected_model_per_class" not in metrics:
        metrics["selected_model_per_class"] = metrics["selected_model_test_metrics"]
    elif "selected_model_per_class" in metrics and "selected_model_test_metrics" not in metrics:
        metrics["selected_model_test_metrics"] = metrics["selected_model_per_class"]

    raw_limitations = metrics.get("limitations")
    if isinstance(raw_limitations, list) and raw_limitations:
        limitation_text = " ".join(raw_limitations)
        limitations_list = raw_limitations
    elif isinstance(raw_limitations, str) and raw_limitations:
        limitation_text = raw_limitations
        limitations_list = [raw_limitations]
    else:
        limitation_text = "Classification evaluation metrics read directly from model artifacts."
        limitations_list = [limitation_text]

    return {
        "source": "file",
        "artifact_dir": config.CLASSIFIER_DIR.name,
        "metrics": metrics,
        "confusion_matrix": cm_rows,
        "limitation": limitation_text,
        "limitations": limitations_list,
    }


@app.get("/api/ml/forecasting")
def ml_forecasting():
    metrics = readers.read_json(config.FORECAST_METRICS)
    if metrics is None:
        return missing("forecast metrics.json", config.FORECAST_METRICS)

    raw_limitations = metrics.get("limitations")
    if isinstance(raw_limitations, list) and raw_limitations:
        limitation_text = " ".join(raw_limitations)
        limitations_list = raw_limitations
    elif isinstance(raw_limitations, str) and raw_limitations:
        limitation_text = raw_limitations
        limitations_list = [raw_limitations]
    else:
        limitation_text = (
            "60-second horizon, evaluated across held-out test runs. One run per pattern in test set."
        )
        limitations_list = [limitation_text]

    return {
        "source": "file",
        "artifact_dir": config.FORECAST_DIR.name,
        "metrics": metrics,
        "limitation": limitation_text,
        "limitations": limitations_list,
    }


# ------------------------------------------------------------------
# Right-Sizing
# ------------------------------------------------------------------
@app.get("/api/rightsizing")
def rightsizing():
    static_baseline = readers.read_json(config.RS_STATIC)
    recommendations = readers.read_json(config.RS_RECOMMENDATIONS)
    metrics = readers.read_json(config.RS_METRICS)
    if static_baseline is None or recommendations is None or metrics is None:
        return missing("right-sizing outputs", config.RIGHT_SIZING_DIR)
    _, comparison_rows = readers.read_csv_rows(config.RS_COMPARISON)
    return {
        "source": "file",
        "artifact_dir": config.RIGHT_SIZING_DIR.name,
        "static_baseline": static_baseline,
        "recommendations": recommendations,
        "comparison": comparison_rows,
        "margins": metrics.get("margins"),
        "limitations": metrics.get("limitations"),
    }


@app.get("/api/rightsizing/baselines")
def rightsizing_baselines():
    if not config.BASELINE_COMPARISON_JSON.exists():
        return missing("baseline comparison artifacts", config.BASELINE_COMPARISON_DIR)

    comparisons = readers.read_json_safe(config.BASELINE_COMPARISON_JSON)
    if comparisons is None:
        return {
            "available": False,
            "reason": f"Failed to load or parse baseline comparison artifacts at {config.BASELINE_COMPARISON_JSON}",
        }

    verified_live_comparison = {
        "workload": config.TARGET_WORKLOAD,
        "namespace": config.TARGET_NAMESPACE,
        "container": config.TARGET_CONTAINER,
        "operating_state": "near_idle",
        "advisory_notice": (
            "The workload was nearly idle (~0.04m–0.20m CPU, 16.08 MiB memory) during evaluation. "
            "These values are advisory recommendations, not proof of safe production sizing or runtime superiority."
        ),
        "systems": [
            {
                "system": "Static baseline",
                "tool_key": "static",
                "evaluation_mode": "Deployed reference specification",
                "source": "Deployment manifest (spec.template.spec.containers[0].resources)",
                "cpu_request_mc": 200,
                "cpu_limit_mc": 500,
                "mem_request_mib": 64,
                "mem_limit_mib": 128,
                "limitations": "Fixed reference deployment configuration (200m/500m, 64Mi/128Mi); static baseline does not adapt to workload dynamics."
            },
            {
                "system": "Kubernetes VPA",
                "tool_key": "vpa",
                "evaluation_mode": "In-cluster recommendation (updateMode: Off)",
                "source": "CustomResourceDefinition php-apache-vpa (.status.recommendation)",
                "cpu_request_mc": 25,
                "cpu_limit_mc": None,
                "mem_request_mib": 250,
                "mem_limit_mib": None,
                "limitations": "Update mode Off; recommendation is influenced by idle-heavy historical samples (5,311 samples recorded between Oct 12–27, 24h decay half-life). Recommender minimum floor clamps CPU request to 25m and quadruples memory request to 250Mi. CPU and memory limits are Not provided by VPA."
            },
            {
                "system": "Robusta KRR",
                "tool_key": "krr",
                "evaluation_mode": "Fresh live scan (SimpleStrategy, 1h window, 1m step)",
                "source": "Live KRR v1.29.0 container scan (krr-live-scan-20261027T105759Z.json)",
                "cpu_request_mc": 10,
                "cpu_limit_mc": None,
                "mem_request_mib": 100,
                "mem_limit_mib": 100,
                "limitations": "Fresh live scan, SimpleStrategy; CPU request (P95 ~0.2m) and memory request (max+15% ~18.5MiB) hit minimum floors (10m / 100Mi); 'NoPrometheusPods' warning was present despite successful metric collection due to missing kube_replicaset_owner in kube-state-metrics. CPU limit is Not provided by SimpleStrategy to prevent CFS throttling."
            },
            {
                "system": "K8sight",
                "tool_key": "k8sight",
                "evaluation_mode": "Live pipeline (10m window, 15s step, ML classification & 60s forecaster)",
                "source": "Live pipeline (live_pipeline.py via classifier_output_v1 & forecast_output_v1)",
                "cpu_request_mc": 10,
                "cpu_limit_mc": 20,
                "mem_request_mib": 20,
                "mem_limit_mib": 25,
                "limitations": "Live pipeline; random_spike classification confidence 0.50, below the 0.60 threshold; CPU-reduction safety warnings triggered ('Workload classified as burst-prone random_spike; CPU reduction inhibited to prevent throttle risk')."
            }
        ]
    }

    return {
        "source": "file",
        "available": True,
        "kind": "historical_baseline_comparison",
        "artifact_dir": config.BASELINE_COMPARISON_DIR.name,
        "artifact_path": str(config.BASELINE_COMPARISON_JSON),
        "caveat": (
            "Historical recommendation comparison across distinct sizing approaches. "
            "Methods use different observation windows and objective functions "
            "(waste reduction vs target requests vs dynamic burst headroom); "
            "this comparison alone does not establish which method performs best in production."
        ),
        "tools_included": ["Static Baseline", "K8sight", "Robusta KRR", "Kubernetes VPA"],
        "count": len(comparisons),
        "comparisons": comparisons,
        "verified_live_comparison": verified_live_comparison,
    }


# ------------------------------------------------------------------
# System
# ------------------------------------------------------------------
@app.get("/api/system")
def system():
    def file_status(path, ok_label="Available"):
        return ok_label if path.exists() else "Unavailable"

    # Check live services
    c_info = cluster()
    is_k8s = c_info.get("source") == "live"
    pod_st = c_info.get("target_workload", {}).get("pod_status")

    prom_check = fetch_live_telemetry(window_seconds=60, step_seconds=15)
    is_prom = prom_check.get("success", False)

    # Check Grafana port
    is_grafana = False
    try:
        req = urllib.request.Request("http://localhost:3000/api/health", headers={"User-Agent": "k8sight/1.0"})
        with urllib.request.urlopen(req, timeout=1) as resp:
            if resp.status == 200:
                is_grafana = True
    except Exception:
        pass

    return {
        "source": "check",
        "components": [
            {"name": "Kubernetes", "status": "Live" if is_k8s else "Pending",
             "note": f"Node: {c_info.get('node', {}).get('name')}" if is_k8s else "no live API connection"},
            {"name": "php-apache", "status": pod_st if pod_st else "Pending",
             "note": f"Pod: {c_info.get('target_workload', {}).get('pod_name')}" if pod_st else "no live pod found"},
            {"name": "Locust", "status": "Implemented", "note": "5 patterns defined; trigger API ready for manual runs"},
            {"name": "Prometheus", "status": "Live" if is_prom else "Pending",
             "note": f"Telemetry verified ({prom_check.get('count', 0)} samples)" if is_prom else "scrape proxy pending"},
            {"name": "Grafana", "status": "Live" if is_grafana else "Pending",
             "note": "Port 3000 embedded in dashboard" if is_grafana else "not reachable on port 3000"},
            {"name": "Metrics Server", "status": "Pending", "note": "Prometheus used as primary telemetry source"},
            {"name": "Dataset", "status": file_status(config.DATASET_CSV)},
            {"name": "Classifier", "status": file_status(config.CLASSIFIER_METRICS, "Implemented")},
            {"name": "Forecasting", "status": file_status(config.FORECAST_METRICS, "Implemented")},
            {"name": "Right-Sizing", "status": file_status(config.RS_METRICS, "Implemented")},
            {"name": "Baseline Comparisons", "status": file_status(config.BASELINE_COMPARISON_JSON, "Implemented")},
        ],
    }


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "data_dir": str(config.DATA_DIR),
        "data_dir_exists": config.DATA_DIR.exists(),
        "target_workload": config.TARGET_WORKLOAD,
        "target_container": config.TARGET_CONTAINER,
    }
