"""
K8sight backend - comparison_pipeline.py

Integrates workload-aware intelligence with:
1. Deployed manifest baseline (PodTemplateSpec requests/limits).
2. K8sight conservative envelope right-sizing recommendations.
3. In-cluster Kubernetes VerticalPodAutoscaler (VPA) custom resources.
4. Robusta KRR offline and live container scan reports.

Preserves Stage 1 PHP-Apache historical baseline comparisons, validates workload/container
identity across all tools, cleanly separates per-container values from deployment-wide totals,
and handles missing tools gracefully with clear explanatory reasons.
"""

import os
import re
import json
import time
import subprocess
from pathlib import Path
from typing import Optional, Dict, List, Any
from datetime import datetime, timezone

import config
import readers
from live_pipeline import get_workload_live_intelligence, get_live_intelligence
from reference_registry import is_workload_reference_validated, get_workload_validation_status


def parse_quantity_cpu_mc(val: Any) -> Optional[float]:
    """Parses Kubernetes CPU quantity string/number into millicores."""
    if val is None or val == "":
        return None
    val_str = str(val).strip()
    if val_str.endswith("m"):
        try:
            return round(float(val_str[:-1]), 1)
        except ValueError:
            return None
    try:
        # If float or integer in cores, multiply by 1000
        return round(float(val_str) * 1000.0, 1)
    except ValueError:
        return None


def parse_quantity_mem_mib(val: Any) -> Optional[float]:
    """Parses Kubernetes memory quantity string/number into MiB."""
    if val is None or val == "":
        return None
    val_str = str(val).strip()
    units = {
        "Ki": 1.0 / 1024.0,
        "Mi": 1.0,
        "Gi": 1024.0,
        "Ti": 1024.0 * 1024.0,
        "K": 1000.0 / (1024.0 * 1024.0),
        "M": (1000.0 * 1000.0) / (1024.0 * 1024.0),
        "G": (1000.0 * 1000.0 * 1000.0) / (1024.0 * 1024.0),
    }
    for suffix, multiplier in units.items():
        if val_str.endswith(suffix):
            try:
                num = float(val_str[:-len(suffix)])
                return round(num * multiplier, 1)
            except ValueError:
                return None
    try:
        # Raw bytes
        return round(float(val_str) / (1024.0 * 1024.0), 1)
    except ValueError:
        return None


def calc_delta_pct(rec_val: Optional[float], base_val: Optional[float]) -> Optional[float]:
    """Calculates percentage change relative to baseline. Returns None if either is missing or baseline is 0."""
    if rec_val is None or base_val is None or base_val <= 0:
        return None
    return round(((rec_val - base_val) / base_val) * 100.0, 1)


# ------------------------------------------------------------------
# VPA Integration
# ------------------------------------------------------------------
def get_vpa_recommendation(
    namespace: str,
    deployment: str,
    container: str,
    vpa_items_override: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Inspects whether a VerticalPodAutoscaler object exists targeting the selected workload.
    Retrieves status.recommendation.containerRecommendations for the selected container.
    Returns clear reason if unavailable or invalid.
    """
    items = vpa_items_override
    if items is None:
        cmd = ["kubectl", "get", "vpa", "-n", namespace, "-o", "json", "--request-timeout=5s"]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode != 0:
                err = res.stderr.strip() or res.stdout.strip()
                return {
                    "available": False,
                    "source": "kubernetes_vpa",
                    "namespace": namespace,
                    "target_workload": deployment,
                    "container": container,
                    "reason": f"VPA query failed or CRD not installed: {err}",
                }
            payload = json.loads(res.stdout)
            items = payload.get("items", [])
        except subprocess.TimeoutExpired:
            return {
                "available": False,
                "source": "kubernetes_vpa",
                "namespace": namespace,
                "target_workload": deployment,
                "container": container,
                "reason": "Kubernetes API server timed out while querying VerticalPodAutoscaler resources.",
            }
        except Exception as exc:
            return {
                "available": False,
                "source": "kubernetes_vpa",
                "namespace": namespace,
                "target_workload": deployment,
                "container": container,
                "reason": f"Failed to retrieve VPA resources: {exc}",
            }

    # Find matching VPA targeting this Deployment
    matched_vpa = None
    for item in items:
        meta = item.get("metadata", {})
        spec = item.get("spec", {})
        target = spec.get("targetRef", {})
        
        # Check namespace and targetRef
        vpa_ns = meta.get("namespace", "default")
        target_kind = target.get("kind")
        target_name = target.get("name")
        
        if vpa_ns == namespace and target_kind == "Deployment" and target_name == deployment:
            matched_vpa = item
            break

    if not matched_vpa:
        return {
            "available": False,
            "source": "kubernetes_vpa",
            "namespace": namespace,
            "target_workload": deployment,
            "container": container,
            "reason": f"No VerticalPodAutoscaler object found targeting Deployment '{deployment}' in namespace '{namespace}'.",
        }

    vpa_meta = matched_vpa.get("metadata", {})
    vpa_name = vpa_meta.get("name", "unknown")
    update_mode = matched_vpa.get("spec", {}).get("updatePolicy", {}).get("updateMode", "Off")
    
    st = matched_vpa.get("status", {})
    recs = st.get("recommendation", {}).get("containerRecommendations", [])
    
    if not recs:
        return {
            "available": False,
            "source": "kubernetes_vpa",
            "vpa_name": vpa_name,
            "namespace": namespace,
            "target_workload": deployment,
            "container": container,
            "update_mode": update_mode,
            "reason": f"VPA '{vpa_name}' targets Deployment '{deployment}' but has not produced any container recommendations yet.",
        }

    matched_c_rec = next((r for r in recs if r.get("containerName") == container), None)
    if not matched_c_rec:
        avail_containers = [r.get("containerName") for r in recs]
        return {
            "available": False,
            "source": "kubernetes_vpa",
            "vpa_name": vpa_name,
            "namespace": namespace,
            "target_workload": deployment,
            "container": container,
            "update_mode": update_mode,
            "reason": f"VPA '{vpa_name}' has recommendations, but none for container '{container}' (available: {avail_containers}).",
        }

    target = matched_c_rec.get("target", {})
    lower = matched_c_rec.get("lowerBound", {})
    upper = matched_c_rec.get("upperBound", {})
    uncapped = matched_c_rec.get("uncappedTarget", {})

    target_cpu_mc = parse_quantity_cpu_mc(target.get("cpu"))
    target_mem_mib = parse_quantity_mem_mib(target.get("memory"))

    return {
        "available": True,
        "source": "kubernetes_vpa",
        "vpa_name": vpa_name,
        "namespace": namespace,
        "target_workload": deployment,
        "container": container,
        "update_mode": update_mode,
        "evaluation_mode": f"In-cluster recommendation (updateMode: {update_mode})",
        "cpu_request_mc": target_cpu_mc,
        "cpu_limit_mc": None,  # Standard VPA does not specify limits
        "mem_request_mib": target_mem_mib,
        "mem_limit_mib": None,  # Standard VPA does not specify limits
        "bounds": {
            "lower": {
                "cpu_request_mc": parse_quantity_cpu_mc(lower.get("cpu")),
                "memory_request_mib": parse_quantity_mem_mib(lower.get("memory")),
            },
            "target": {
                "cpu_request_mc": target_cpu_mc,
                "memory_request_mib": target_mem_mib,
            },
            "upper": {
                "cpu_request_mc": parse_quantity_cpu_mc(upper.get("cpu")),
                "memory_request_mib": parse_quantity_mem_mib(upper.get("memory")),
            },
            "uncapped_target": {
                "cpu_request_mc": parse_quantity_cpu_mc(uncapped.get("cpu")),
                "memory_request_mib": parse_quantity_mem_mib(uncapped.get("memory")),
            },
        },
        "limitations": f"In-cluster VPA (updateMode: {update_mode}); limits are not provided by standard VPA to maintain cluster scheduling flexibility.",
        "note": f"CustomResourceDefinition {vpa_name} (.status.recommendation)",
    }


# ------------------------------------------------------------------
# Robusta KRR Integration
# ------------------------------------------------------------------
def parse_krr_report_timestamp(filename: str, report_data: Optional[Dict[str, Any]] = None) -> Optional[datetime]:
    """
    Derives the scan timestamp from the validated report filename or trustworthy report metadata.
    Priorities:
      1. Valid full timestamp in filename (YYYYMMDDTHHMMSSZ) takes precedence.
      2. If filename contains only YYYYMMDD, check whether report_data.config.start_time provides
         a valid, more precise timestamp. If not, fall back to midnight UTC.
      3. If filename has no date or timestamp, check report_data metadata.
      4. Invalid filename and metadata return None.
    Does NOT use filesystem modification time as the scan timestamp when filename provides a valid scan timestamp.
    Returns datetime with UTC timezone or None if missing or invalid.
    """
    # 1. Full timestamp in filename has highest priority: YYYYMMDDTHHMMSSZ (e.g. krr-live-scan-20261027T105759Z.json)
    m_iso = re.search(r'(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z', filename)
    if m_iso:
        try:
            year, month, day, hour, minute, second = map(int, m_iso.groups())
            return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass

    # Helper to extract precise metadata timestamp from report_data.config.start_time
    def _extract_metadata_timestamp() -> Optional[datetime]:
        if report_data and isinstance(report_data, dict):
            cfg = report_data.get("config", {})
            start_time = cfg.get("start_time")
            if start_time:
                if isinstance(start_time, (int, float)) and start_time > 0:
                    try:
                        return datetime.fromtimestamp(start_time, tz=timezone.utc)
                    except (ValueError, OSError):
                        pass
                elif isinstance(start_time, str):
                    try:
                        dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                    except (ValueError, TypeError):
                        pass
        return None

    # 2. Check filename for date-only format: YYYYMMDD (e.g. krr-deployments-recheck-20261013.json)
    m_date = re.search(r'(\d{4})(\d{2})(\d{2})', filename)
    if m_date:
        # First check whether report_data.config.start_time provides a valid, more precise timestamp
        meta_dt = _extract_metadata_timestamp()
        if meta_dt is not None:
            return meta_dt
        # Use the date-only filename at midnight UTC only when precise metadata is unavailable or invalid
        try:
            year, month, day = map(int, m_date.groups())
            return datetime(year, month, day, 0, 0, 0, tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass

    # 3. If filename has no date or timestamp, check whether metadata provides a valid timestamp
    meta_dt = _extract_metadata_timestamp()
    if meta_dt is not None:
        return meta_dt

    return None


def evaluate_krr_freshness(
    report_dt: Optional[datetime],
    reference_time: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Evaluates KRR scan freshness based on scan timestamp.
    Thresholds:
      - current: age <= 24 hours (86,400s)
      - aging:   24 hours < age <= 7 days (604,800s)
      - stale:   age > 7 days (> 604,800s)
    If timestamp is None or invalid:
      - freshness_status: "unknown"
      - report_age_seconds: None
      - report_age_human: None
      - is_historical: None
    """
    if report_dt is None:
        return {
            "report_timestamp": None,
            "report_age_seconds": None,
            "report_age_human": None,
            "freshness_status": "unknown",
            "is_historical": None,
        }

    now_ts = reference_time if reference_time is not None else time.time()
    scan_ts = report_dt.timestamp()
    age_seconds = max(0, int(now_ts - scan_ts))

    if age_seconds <= 86400:
        freshness_status = "current"
        is_historical = False
    elif age_seconds <= 604800:
        freshness_status = "aging"
        is_historical = True
    else:
        freshness_status = "stale"
        is_historical = True

    days = age_seconds // 86400
    hours = (age_seconds % 86400) // 3600
    minutes = (age_seconds % 3600) // 60

    if days > 0:
        age_human = f"{days} day{'s' if days != 1 else ''} ago"
    elif hours > 0:
        age_human = f"{hours} hour{'s' if hours != 1 else ''} ago"
    elif minutes > 0:
        age_human = f"{minutes} min ago"
    else:
        age_human = f"{age_seconds} sec ago"

    return {
        "report_timestamp": report_dt.isoformat(),
        "report_age_seconds": age_seconds,
        "report_age_human": age_human,
        "freshness_status": freshness_status,
        "is_historical": is_historical,
    }


def get_krr_recommendation(
    namespace: str,
    deployment: str,
    container: str,
    reports_dir: Optional[Path] = None,
    scan_override: Optional[List[Dict[str, Any]]] = None,
    reference_time: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Reuses genuine Robusta KRR scan reports from reports/krr/*.json.
    Verifies workload, namespace, container and report identity.
    Extracts scan timestamp, evaluates freshness (current, aging, stale, unknown),
    and returns offline scan recommendations.
    """
    matching_scan = None
    if scan_override is not None:
        for item in scan_override:
            if isinstance(item, tuple):
                s, mock_name, mock_raw = item
            else:
                s = item
                mock_name = s.get("_report_file", "simulated_fixture.json")
                mock_raw = s.get("_report_data")
            obj = s.get("object", {})
            if (
                obj.get("kind") == "Deployment"
                and obj.get("namespace") == namespace
                and obj.get("name") == deployment
                and (obj.get("container") == container or s.get("container") == container or obj.get("container") is None)
            ):
                matching_scan = (s, mock_name, mock_raw)
                break
    else:
        krr_dir = reports_dir or (config.DATA_DIR / "reports" / "krr")
        if not krr_dir.exists() or not krr_dir.is_dir():
            return {
                "available": False,
                "source": "robusta_krr_report",
                "source_report": None,
                "report_file": None,
                "report_timestamp": None,
                "report_age_seconds": None,
                "report_age_human": None,
                "freshness_status": "unknown",
                "is_historical": None,
                "namespace": namespace,
                "target_workload": deployment,
                "container": container,
                "evaluation_mode": "Offline container scan report",
                "reason": f"Robusta KRR reports directory not found at {krr_dir}.",
            }

        def _report_sort_key(p: Path):
            dt = parse_krr_report_timestamp(p.name)
            if dt:
                return dt.timestamp()
            return p.stat().st_mtime

        report_files = sorted(krr_dir.glob("*.json"), key=_report_sort_key, reverse=True)
        if not report_files:
            return {
                "available": False,
                "source": "robusta_krr_report",
                "source_report": None,
                "report_file": None,
                "report_timestamp": None,
                "report_age_seconds": None,
                "report_age_human": None,
                "freshness_status": "unknown",
                "is_historical": None,
                "namespace": namespace,
                "target_workload": deployment,
                "container": container,
                "evaluation_mode": "Offline container scan report",
                "reason": f"No KRR JSON report files found in {krr_dir}.",
            }

        for rf in report_files:
            try:
                with open(rf, "r", encoding="utf-8") as f:
                    d = json.load(f)
                scans = d.get("scans", [])
                for s in scans:
                    obj = s.get("object", {})
                    s_kind = obj.get("kind")
                    s_ns = obj.get("namespace")
                    s_name = obj.get("name")
                    s_container = obj.get("container") or s.get("container")

                    if s_kind == "Deployment" and s_ns == namespace and s_name == deployment:
                        # If container matches or container in scan is None (single container scan)
                        if s_container == container or s_container is None:
                            matching_scan = (s, rf.name, d)
                            break
                if matching_scan:
                    break
            except Exception:
                continue

    if not matching_scan:
        return {
            "available": False,
            "source": "robusta_krr_report",
            "source_report": None,
            "report_file": None,
            "report_timestamp": None,
            "report_age_seconds": None,
            "report_age_human": None,
            "freshness_status": "unknown",
            "is_historical": None,
            "namespace": namespace,
            "target_workload": deployment,
            "container": container,
            "evaluation_mode": "Offline container scan report",
            "reason": f"No Robusta KRR scan report found for workload '{deployment}' (container '{container}') in namespace '{namespace}'.",
        }

    scan_obj, report_filename, report_raw = matching_scan
    report_dt = parse_krr_report_timestamp(report_filename, report_raw)
    freshness = evaluate_krr_freshness(report_dt, reference_time=reference_time)

    rec = scan_obj.get("recommended", {})
    reqs = rec.get("requests", {})
    lims = rec.get("limits", {})

    cpu_req_val = reqs.get("cpu", {}).get("value")
    mem_req_val = reqs.get("memory", {}).get("value")
    cpu_lim_val = lims.get("cpu", {}).get("value")
    mem_lim_val = lims.get("memory", {}).get("value")

    # In KRR JSON format: cpu value is in cores (float), memory value is in bytes (float)
    cpu_req_mc = round(cpu_req_val * 1000.0, 1) if cpu_req_val is not None else None
    mem_req_mib = round(mem_req_val / (1024.0 * 1024.0), 1) if mem_req_val is not None else None
    cpu_lim_mc = round(cpu_lim_val * 1000.0, 1) if cpu_lim_val is not None else None
    mem_lim_mib = round(mem_lim_val / (1024.0 * 1024.0), 1) if mem_lim_val is not None else None

    strategy = scan_obj.get("strategy") or "SimpleStrategy"
    warnings = scan_obj.get("object", {}).get("warnings", [])

    return {
        "available": True,
        "source": "robusta_krr_report",
        "source_report": report_filename,
        "report_file": report_filename,
        "report_timestamp": freshness["report_timestamp"],
        "report_age_seconds": freshness["report_age_seconds"],
        "report_age_human": freshness["report_age_human"],
        "freshness_status": freshness["freshness_status"],
        "is_historical": freshness["is_historical"],
        "namespace": namespace,
        "target_workload": deployment,
        "container": container,
        "strategy": strategy,
        "evaluation_mode": f"Offline container scan report ({strategy})",
        "cpu_request_mc": cpu_req_mc,
        "cpu_limit_mc": cpu_lim_mc,
        "mem_request_mib": mem_req_mib,
        "mem_limit_mib": mem_lim_mib,
        "warnings": warnings,
        "limitations": (
            f"Offline Robusta KRR scan report ({strategy}); "
            f"CPU limit is {'Not provided by SimpleStrategy to prevent CFS throttling' if cpu_lim_mc is None else f'{cpu_lim_mc}m'}. "
            f"Report freshness: {freshness['freshness_status']}."
        ),
        "note": (
            f"Offline Robusta KRR scan report ({report_filename}, scan: {freshness['report_age_human']}; status: {freshness['freshness_status']})"
            if freshness["report_age_human"]
            else f"Offline Robusta KRR scan report ({report_filename}; status: unknown)"
        ),
    }


# ------------------------------------------------------------------
# Deployed Manifest Baseline Retrieval
# ------------------------------------------------------------------
def get_deployed_manifest_baseline(
    matched_dep: Optional[Dict[str, Any]],
    container_name: str,
) -> Dict[str, Any]:
    """
    Extracts actual per-container requests and limits from Kubernetes PodTemplateSpec.
    """
    if not matched_dep:
        return {
            "available": False,
            "configured": False,
            "evaluation_mode": "Workload manifest not available",
            "source": "kubernetes_manifest",
            "cpu_request_mc": None,
            "cpu_limit_mc": None,
            "mem_request_mib": None,
            "mem_limit_mib": None,
            "limitations": "Workload manifest not available.",
            "note": "Deployment manifest (spec.template.spec.containers[name].resources)",
        }

    c_match = None
    # Check PodTemplateSpec containers
    for c in matched_dep.get("containers", []):
        if c.get("name") == container_name:
            c_match = c
            break

    # Check pod containers if not found in top-level containers
    if not c_match:
        for p in matched_dep.get("pods", []):
            for c in p.get("containers", []):
                if c.get("name") == container_name:
                    c_match = c
                    break
            if c_match:
                break

    if not c_match:
        return {
            "available": False,
            "configured": False,
            "evaluation_mode": "Workload manifest not available",
            "source": "kubernetes_manifest",
            "cpu_request_mc": None,
            "cpu_limit_mc": None,
            "mem_request_mib": None,
            "mem_limit_mib": None,
            "limitations": f"Container '{container_name}' not found in deployment manifest.",
            "note": "Deployment manifest (spec.template.spec.containers[name].resources)",
        }

    cpu_req = c_match.get("cpu_request_mc")
    cpu_lim = c_match.get("cpu_limit_mc")
    mem_req = c_match.get("memory_request_mib")
    mem_lim = c_match.get("memory_limit_mib")

    configured = any(v is not None for v in [cpu_req, cpu_lim, mem_req, mem_lim])

    return {
        "available": True,
        "configured": configured,
        "source": "kubernetes_manifest",
        "container": container_name,
        "evaluation_mode": "Deployed reference specification",
        "cpu_request_mc": cpu_req,
        "cpu_limit_mc": cpu_lim,
        "mem_request_mib": mem_req,
        "mem_limit_mib": mem_lim,
        "limitations": (
            f"Fixed deployment configuration ({cpu_req or 'unset'}m/{cpu_lim or 'unset'}m, {mem_req or 'unset'}Mi/{mem_lim or 'unset'}Mi); does not adapt to workload dynamics."
            if configured
            else "No baseline requests/limits configured in container manifest."
        ),
        "note": "Deployment manifest (spec.template.spec.containers[name].resources)",
    }


# ------------------------------------------------------------------
# Workload-Specific Comparison Aggregator
# ------------------------------------------------------------------
def get_workload_comparison(
    namespace: str,
    deployment: str,
    container: Optional[str] = None,
    matched_dep: Optional[Dict[str, Any]] = None,
    discovery: Optional[Dict[str, Any]] = None,
    vpa_override: Optional[List[Dict[str, Any]]] = None,
    krr_override: Optional[List[Dict[str, Any]]] = None,
    intel_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Executes the multi-baseline comparison for any selected Kubernetes workload and container:
    1. Validates namespace, deployment and container.
    2. Retrieves deployed manifest baseline.
    3. Retrieves K8sight conservative envelope recommendation.
    4. Retrieves in-cluster Kubernetes VPA recommendation.
    5. Retrieves Robusta KRR container scan recommendation.
    6. Computes per-container comparisons and deltas.
    7. Computes total deployment cluster allocation across replicas, strictly separated.
    """
    provisional_c = container or ("hpa-example" if (namespace == "default" and deployment == "php-apache") else None)
    is_provisional_ref = is_workload_reference_validated(namespace, deployment, provisional_c)

    # 1. Validation against discovery if matched_dep not provided
    if matched_dep is None and discovery and discovery.get("connected"):
        for ns_obj in discovery.get("namespaces", []):
            if ns_obj.get("name") == namespace:
                for d in ns_obj.get("deployments", []):
                    if d.get("name") == deployment:
                        matched_dep = d
                        break

    if not matched_dep and not is_provisional_ref:
        return {
            "available": False,
            "live_status": "workload_not_found",
            "target_workload": deployment,
            "namespace": namespace,
            "container": container,
            "reason": f"Deployment '{deployment}' was not found in namespace '{namespace}'.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # 2. Container resolution and validation
    container_names = []
    if matched_dep:
        # Check template containers
        for c in matched_dep.get("containers", []):
            c_name = c.get("name")
            if c_name and c_name not in container_names and c_name != "POD":
                container_names.append(c_name)
        # Check pod containers
        for p in matched_dep.get("pods", []):
            for c in p.get("containers", []):
                c_name = c.get("name")
                if c_name and c_name not in container_names and c_name != "POD":
                    container_names.append(c_name)

    if not container:
        if len(container_names) > 1:
            return {
                "available": False,
                "live_status": "container_selection_required",
                "target_workload": deployment,
                "namespace": namespace,
                "container": None,
                "available_containers": container_names,
                "reason": f"Deployment '{deployment}' has {len(container_names)} containers ({', '.join(container_names)}). Explicit container selection is required.",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        elif len(container_names) == 1:
            selected_container = container_names[0]
        else:
            selected_container = "hpa-example" if is_provisional_ref else "default"
    else:
        if container_names and container not in container_names:
            return {
                "available": False,
                "live_status": "invalid_container",
                "target_workload": deployment,
                "namespace": namespace,
                "container": container,
                "available_containers": container_names,
                "reason": f"Container '{container}' does not belong to deployment '{deployment}' (valid containers: {container_names}).",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        selected_container = container

    # Exact reference validation based on resolved container
    is_reference = is_workload_reference_validated(namespace, deployment, selected_container)
    validation_status, advisory_notice = get_workload_validation_status(namespace, deployment, selected_container)

    # 3. Retrieve Deployed Manifest Baseline
    baseline = get_deployed_manifest_baseline(matched_dep, selected_container)

    # 4. Retrieve K8sight Live Recommendation
    if intel_override is not None:
        intel_res = intel_override
    else:
        if is_reference and (container is None or container == "hpa-example"):
            intel_res = get_live_intelligence()
        else:
            intel_res = get_workload_live_intelligence(
                namespace=namespace,
                deployment=deployment,
                container=selected_container,
                matched_dep=matched_dep,
                discovery=discovery,
            )

    k8sight_available = intel_res.get("available", False)
    k8sight_reason = intel_res.get("reason")
    k8sight_rec = intel_res.get("recommendation", {})
    k8sight_recommended = k8sight_rec.get("recommended", {}) if k8sight_rec else {}

    k8sight_cpu_req = k8sight_recommended.get("cpu_request_mc")
    k8sight_cpu_lim = k8sight_recommended.get("cpu_limit_mc")
    k8sight_mem_req = k8sight_recommended.get("memory_request_mib")
    k8sight_mem_lim = k8sight_recommended.get("memory_limit_mib")

    # 5. Retrieve VPA Recommendation
    vpa_res = get_vpa_recommendation(
        namespace=namespace,
        deployment=deployment,
        container=selected_container,
        vpa_items_override=vpa_override,
    )

    # 6. Retrieve Robusta KRR Recommendation
    krr_res = get_krr_recommendation(
        namespace=namespace,
        deployment=deployment,
        container=selected_container,
        scan_override=krr_override,
    )

    # 7. Construct Per-Container Comparison Systems
    systems = [
        {
            "system": "Static baseline",
            "tool_key": "static",
            "badge_type": "badge-neutral",
            "badge_text": "Reference Deployed Spec",
            "available": baseline["available"],
            "configured": baseline["configured"],
            "evaluation_mode": baseline["evaluation_mode"],
            "source": baseline["note"],
            "cpu_request_mc": baseline["cpu_request_mc"],
            "cpu_limit_mc": baseline["cpu_limit_mc"],
            "mem_request_mib": baseline["mem_request_mib"],
            "mem_limit_mib": baseline["mem_limit_mib"],
            "limitations": baseline["limitations"],
        },
        {
            "system": "Kubernetes VPA",
            "tool_key": "vpa",
            "badge_type": "badge-neutral",
            "badge_text": "In-Cluster Autoscaler",
            "available": vpa_res["available"],
            "reason": vpa_res.get("reason"),
            "evaluation_mode": vpa_res.get("evaluation_mode", "In-cluster recommendation"),
            "source": vpa_res.get("note", "CustomResourceDefinition VerticalPodAutoscaler"),
            "vpa_name": vpa_res.get("vpa_name"),
            "update_mode": vpa_res.get("update_mode"),
            "cpu_request_mc": vpa_res.get("cpu_request_mc"),
            "cpu_limit_mc": vpa_res.get("cpu_limit_mc"),
            "mem_request_mib": vpa_res.get("mem_request_mib"),
            "mem_limit_mib": vpa_res.get("mem_limit_mib"),
            "bounds": vpa_res.get("bounds"),
            "cpu_request_delta_pct": calc_delta_pct(vpa_res.get("cpu_request_mc"), baseline["cpu_request_mc"]),
            "mem_request_delta_pct": calc_delta_pct(vpa_res.get("mem_request_mib"), baseline["mem_request_mib"]),
            "limitations": vpa_res.get("limitations", "Limits are not provided by standard VPA."),
        },
        {
            "system": "Robusta KRR",
            "tool_key": "krr",
            "badge_type": "badge-warning",
            "badge_text": "Offline Scan Report" if krr_res.get("available") else "Scan Unavailable",
            "available": krr_res["available"],
            "reason": krr_res.get("reason"),
            "evaluation_mode": krr_res.get("evaluation_mode", "Offline container scan report"),
            "source": krr_res.get("note", "Offline Robusta KRR container scan report"),
            "source_report": krr_res.get("source_report") or krr_res.get("report_file"),
            "report_file": krr_res.get("report_file"),
            "report_timestamp": krr_res.get("report_timestamp"),
            "report_age_seconds": krr_res.get("report_age_seconds"),
            "report_age_human": krr_res.get("report_age_human"),
            "freshness_status": krr_res.get("freshness_status", "unknown"),
            "is_historical": krr_res.get("is_historical"),
            "strategy": krr_res.get("strategy"),
            "warnings": krr_res.get("warnings", []),
            "cpu_request_mc": krr_res.get("cpu_request_mc"),
            "cpu_limit_mc": krr_res.get("cpu_limit_mc"),
            "mem_request_mib": krr_res.get("mem_request_mib"),
            "mem_limit_mib": krr_res.get("mem_limit_mib"),
            "cpu_request_delta_pct": calc_delta_pct(krr_res.get("cpu_request_mc"), baseline["cpu_request_mc"]),
            "mem_request_delta_pct": calc_delta_pct(krr_res.get("mem_request_mib"), baseline["mem_request_mib"]),
            "limitations": krr_res.get("limitations", "CPU limit is Not provided by SimpleStrategy to prevent CFS throttling."),
        },
        {
            "system": "K8sight",
            "tool_key": "k8sight",
            "badge_type": "badge-primary",
            "badge_text": "Live ML Pipeline",
            "available": k8sight_available,
            "reason": k8sight_reason,
            "evaluation_mode": "Live pipeline (10m window, 15s step, ML classification & 60s forecaster)",
            "source": f"Live pipeline (live_pipeline.py via {intel_res.get('classification', {}).get('model', 'RandomForest V2')})",
            "cpu_request_mc": k8sight_cpu_req,
            "cpu_limit_mc": k8sight_cpu_lim,
            "mem_request_mib": k8sight_mem_req,
            "mem_limit_mib": k8sight_mem_lim,
            "cpu_request_delta_pct": calc_delta_pct(k8sight_cpu_req, baseline["cpu_request_mc"]),
            "cpu_limit_delta_pct": calc_delta_pct(k8sight_cpu_lim, baseline["cpu_limit_mc"]),
            "mem_request_delta_pct": calc_delta_pct(k8sight_mem_req, baseline["mem_request_mib"]),
            "mem_limit_delta_pct": calc_delta_pct(k8sight_mem_lim, baseline["mem_limit_mib"]),
            "action": k8sight_rec.get("action") if k8sight_rec else None,
            "candidate_action": k8sight_rec.get("candidate_action") if k8sight_rec else None,
            "reduction_advisory_only": k8sight_rec.get("reduction_advisory_only", False) if k8sight_rec else False,
            "cpu_candidate_action": k8sight_rec.get("cpu_candidate_action") if k8sight_rec else None,
            "mem_candidate_action": k8sight_rec.get("mem_candidate_action") if k8sight_rec else None,
            "action_reason": k8sight_rec.get("action_reason") if k8sight_rec else None,
            "aggregation_strategy": "conservative_maximum_envelope",
            "safety_warnings": k8sight_rec.get("safety_warnings", []) if k8sight_rec else [],
            "limitations": (
                "Live ML pipeline with conservative envelope. "
                + (f"Advisory: {intel_res.get('advisory_notice', {}).get('message')}" if intel_res.get("advisory_notice") else "")
            ),
        },
    ]

    # 8. Compute Total Deployment Allocation (Separated from Per-Container)
    desired_rep = matched_dep.get("desired_replicas", 1) if matched_dep else 1
    ready_rep = matched_dep.get("ready_replicas", 0) if matched_dep else 0

    total_deployment_allocation = {
        "scope": "deployment_aggregate",
        "deployment": deployment,
        "namespace": namespace,
        "container": selected_container,
        "desired_replicas": desired_rep,
        "ready_replicas": ready_rep,
        "k8sight_per_container_recommendation": {
            "cpu_request_mc": k8sight_cpu_req,
            "cpu_limit_mc": k8sight_cpu_lim,
            "memory_request_mib": k8sight_mem_req,
            "memory_limit_mib": k8sight_mem_lim,
        },
        "total_k8sight_deployment_requests": {
            "cpu_request_mc": (desired_rep * k8sight_cpu_req) if k8sight_cpu_req is not None else None,
            "memory_request_mib": (desired_rep * k8sight_mem_req) if k8sight_mem_req is not None else None,
        },
        "total_k8sight_deployment_limits": {
            "cpu_limit_mc": (desired_rep * k8sight_cpu_lim) if k8sight_cpu_lim is not None else None,
            "memory_limit_mib": (desired_rep * k8sight_mem_lim) if k8sight_mem_lim is not None else None,
        },
        "total_baseline_deployment_requests": {
            "cpu_request_mc": (desired_rep * baseline["cpu_request_mc"]) if baseline["cpu_request_mc"] is not None else None,
            "memory_request_mib": (desired_rep * baseline["mem_request_mib"]) if baseline["mem_request_mib"] is not None else None,
        },
        "total_baseline_deployment_limits": {
            "cpu_limit_mc": (desired_rep * baseline["cpu_limit_mc"]) if baseline["cpu_limit_mc"] is not None else None,
            "memory_limit_mib": (desired_rep * baseline["mem_limit_mib"]) if baseline["mem_limit_mib"] is not None else None,
        },
        "clarification": f"Per-container values specify the sizing for container '{selected_container}' in PodTemplateSpec. Total deployment allocation represents cluster-wide commitments multiplied across all {desired_rep} replicas.",
    }

    # 9. Return structured comparison response
    return {
        "available": True,
        "source": "workload_comparison",
        "kind": "workload_recommendation_comparison",
        "target_workload": deployment,
        "deployment": deployment,
        "namespace": namespace,
        "container": selected_container,
        "is_reference_workload": is_reference,
        "validation_status": intel_res.get("validation_status") or validation_status,
        "advisory_notice": intel_res.get("advisory_notice") or advisory_notice,
        "deployed_manifest_baseline": baseline,
        "k8sight_recommendation": {
            "available": k8sight_available,
            "reason": k8sight_reason,
            "recommended": k8sight_recommended,
            "action": k8sight_rec.get("action") if k8sight_rec else None,
            "action_reason": k8sight_rec.get("action_reason") if k8sight_rec else None,
            "classification": intel_res.get("classification"),
            "cpu_forecast": intel_res.get("cpu_forecast"),
        },
        "vpa": vpa_res,
        "krr": krr_res,
        "per_container_comparison": {
            "scope": "container",
            "container": selected_container,
            "systems": systems,
        },
        "total_deployment_allocation": total_deployment_allocation,
        "caveat": (
            "Cross-tool recommendation comparison across distinct sizing philosophies. "
            "Static Baseline reflects the configured PodTemplateSpec. VPA targets idle-discounted observation windows without limits. "
            "Robusta KRR applies P95/max heuristics via SimpleStrategy. K8sight computes a conservative maximum envelope driven by ML classification and 60s CPU forecasting."
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

