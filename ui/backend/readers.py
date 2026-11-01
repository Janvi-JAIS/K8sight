"""
K8sight backend - readers.py

Every function here either returns real data read from a file, or a
structured "not available" response - never a made-up number. Nothing in
this file computes a recommendation, a metric, or a forecast; it only
reads what forecast_workload.py / train_workload_classifier.py /
right_sizing_engine.py already produced.
"""

import json
import csv
from pathlib import Path


def read_json(path: Path):
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def read_text(path: Path):
    if not path.exists():
        return None
    return path.read_text()


def read_csv_rows(path: Path, limit: int = None):
    """Returns (fieldnames, rows) or (None, None) if the file doesn't exist."""
    if not path.exists():
        return None, None
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            rows.append(row)
        return reader.fieldnames, rows


def dataset_summary(csv_path: Path):
    """Row counts per pattern, basic CPU/memory stats, without needing pandas."""
    fieldnames, rows = read_csv_rows(csv_path)
    if rows is None:
        return None
    by_pattern = {}
    for r in rows:
        p = r["pattern"]
        by_pattern.setdefault(p, {"count": 0, "cpu_mc": [], "mem_mib": []})
        by_pattern[p]["count"] += 1
        by_pattern[p]["cpu_mc"].append(float(r["cpu_millicores"]))
        by_pattern[p]["mem_mib"].append(float(r["memory_mib"]))

    summary = {}
    for p, d in by_pattern.items():
        cpu = d["cpu_mc"]
        mem = d["mem_mib"]
        summary[p] = {
            "count": d["count"],
            "cpu_millicores": {"min": round(min(cpu), 2), "max": round(max(cpu), 2),
                               "mean": round(sum(cpu) / len(cpu), 2)},
            "memory_mib": {"min": round(min(mem), 2), "max": round(max(mem), 2),
                          "mean": round(sum(mem) / len(mem), 2)},
        }
    return {
        "total_observations": len(rows),
        "columns": fieldnames,
        "distribution": {p: d["count"] for p, d in by_pattern.items()},
        "per_pattern_stats": summary,
        "preview_rows": rows[:10],
    }

import math

def sanitize_floats(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    elif isinstance(obj, dict):
        return {k: sanitize_floats(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [sanitize_floats(v) for v in obj]
    return obj

def read_json_safe(path: Path):
    if not path.exists():
        return None
    try:
        with open(path) as f:
            data = json.load(f)
        return sanitize_floats(data)
    except Exception:
        return None
