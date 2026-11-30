"""
K8sight backend - config.py

ONE place that says where the real K8sight artifacts live. Change DATA_DIR
to your actual project directory before running the backend - everything
else in this API reads from paths built off this single value.
"""

from pathlib import Path
import os

# Project root derived dynamically from file location, with optional K8SIGHT_DATA_DIR override
_DERIVED_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("K8SIGHT_DATA_DIR", str(_DERIVED_ROOT)))

# Multi-run benchmark observation dataset (used for telemetry readers & monitoring series)
DATASET_CSV = DATA_DIR / "combined_all_patterns_ml.csv"

# V2 Group-aware feature-window dataset (37 runs, 348 windows: 255 train, 93 test)
DATASET_V2_DIR = DATA_DIR / "dataset_schema_v1" / "training_datasets" / "k8sight_cpu_memory_v2"
FEATURE_WINDOWS_CSV = DATASET_V2_DIR / "feature_windows.csv"
FEATURE_WINDOWS_JSON = DATASET_V2_DIR / "feature_windows.json"
SPLIT_MAPPING_JSON = DATASET_V2_DIR / "split_mapping.json"

# The corrected classifier run lives in its own subfolder, not directly
# under DATA_DIR like the other artifacts - point at it explicitly.
# Prefer classifier_output_v2 (approved Day 2 production model) when present;
# fall back to classifier_output_v1 (historical baseline), then legacy classifier_output.
# Can also be explicitly overridden with K8SIGHT_CLASSIFIER_DIR.
_default_classifier_dir = (
    DATA_DIR / "classifier_output_v2"
    if (DATA_DIR / "classifier_output_v2").exists()
    else DATA_DIR / "classifier_output_v1"
    if (DATA_DIR / "classifier_output_v1").exists()
    else DATA_DIR / "classifier_output"
)
CLASSIFIER_DIR = Path(os.environ.get("K8SIGHT_CLASSIFIER_DIR", str(_default_classifier_dir)))
_default_forecast_dir = (
    DATA_DIR / "forecast_output_v2"
    if (DATA_DIR / "forecast_output_v2").exists()
    else DATA_DIR / "forecast_output_v1"
    if (DATA_DIR / "forecast_output_v1").exists()
    else DATA_DIR / "forecast_output"
)
FORECAST_DIR = Path(os.environ.get("K8SIGHT_FORECAST_DIR", str(_default_forecast_dir)))
_default_rs_dir = (
    DATA_DIR / "right_sizing_output_v2"
    if (DATA_DIR / "right_sizing_output_v2").exists()
    else DATA_DIR / "right_sizing_output_v1"
    if (DATA_DIR / "right_sizing_output_v1").exists()
    else DATA_DIR / "right_sizing_output"
)
RIGHT_SIZING_DIR = Path(os.environ.get("K8SIGHT_RIGHT_SIZING_DIR", str(_default_rs_dir)))

CLASSIFIER_METRICS = CLASSIFIER_DIR / "metrics.json"
CLASSIFIER_CM = CLASSIFIER_DIR / "confusion_matrix.csv"
CLASSIFIER_REPORT = CLASSIFIER_DIR / "classification_report.txt"
CLASSIFIER_MODEL_PATH = CLASSIFIER_DIR / "workload_classifier.joblib"

FORECAST_METRICS = FORECAST_DIR / "metrics.json"
FORECAST_MODEL_PATH = FORECAST_DIR / "forecasters.joblib"

RS_STATIC = RIGHT_SIZING_DIR / "static_baseline.json"
RS_RECOMMENDATIONS = RIGHT_SIZING_DIR / "recommendations.json"
RS_COMPARISON = RIGHT_SIZING_DIR / "comparison.csv"
RS_METRICS = RIGHT_SIZING_DIR / "metrics.json"

# Multi-baseline comparison artifacts (K8sight vs Robusta KRR vs Kubernetes VPA)
_default_baseline_dir = (
    DATA_DIR / "baseline_comparison_output_v4"
    if (DATA_DIR / "baseline_comparison_output_v4").exists()
    else DATA_DIR / "baseline_comparison_output_v3"
    if (DATA_DIR / "baseline_comparison_output_v3").exists()
    else DATA_DIR / "baseline_comparison_output_v1"
    if (DATA_DIR / "baseline_comparison_output_v1").exists()
    else DATA_DIR / "baseline_comparison_output"
)
BASELINE_COMPARISON_DIR = Path(os.environ.get("K8SIGHT_BASELINE_DIR", str(_default_baseline_dir)))
BASELINE_COMPARISON_JSON = BASELINE_COMPARISON_DIR / "baseline_comparison.json"
BASELINE_COMPARISON_CSV = BASELINE_COMPARISON_DIR / "baseline_comparison.csv"
KRR_REPORTS_DIR = DATA_DIR / "reports" / "krr"

# Live Telemetry & Target Workload Configuration
def _get_prometheus_url() -> str:
    env_url = os.environ.get("K8SIGHT_PROMETHEUS_URL")
    if env_url:
        return env_url
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 19091), timeout=0.1):
            return "http://127.0.0.1:19091"
    except OSError:
        pass
    return "http://localhost:9090"

PROMETHEUS_URL = _get_prometheus_url()
TARGET_WORKLOAD = "php-apache"
TARGET_CONTAINER = "hpa-example"
TARGET_NAMESPACE = "default"

# Kubernetes fallback config if live cluster query fails
KNOWN_CLUSTER_CONFIG = {
    "node": "desktop-control-plane",
    "target_workload": "php-apache",
    "cpu_request_mc": 200,
    "cpu_limit_mc": 500,
    "memory_request_mib": 64,
    "memory_limit_mib": 128,
}

WORKLOAD_PATTERNS = [
    {"id": "stable", "name": "Stable", "description": "Constant, low-variance load.",
     "duration_seconds": 300, "config": "10 users, spawn rate 5"},
    {"id": "increasing", "name": "Increasing", "description": "Load ramps steadily from low to high.",
     "duration_seconds": 600, "config": "5 -> 100 users over 10 min"},
    {"id": "periodic", "name": "Periodic", "description": "Load oscillates smoothly (sine wave).",
     "duration_seconds": 600, "config": "5-60 users, 120s cycle"},
    {"id": "spike", "name": "Spike", "description": "Baseline load with a sudden short burst.",
     "duration_seconds": 360, "config": "5 -> 80 users for 60s, then back down"},
    {"id": "random_spike", "name": "Random Spike", "description": "Baseline load with unpredictable random bursts.",
     "duration_seconds": 600, "config": "8 baseline, 25% chance of a 20-45 user burst every 15s"},
]
