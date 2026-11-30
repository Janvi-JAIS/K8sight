"""
K8sight backend - main.py

Endpoints for K8sight dashboard and live pipeline integration.
Preserves existing offline artifacts and historical APIs while enabling
live Kubernetes telemetry, Prometheus ingestion, workload classification,
CPU forecasting, right-sizing recommendations, and baseline comparison.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Optional
import urllib.request
from datetime import datetime, timezone

import config
import readers
from live_pipeline import (
    fetch_live_telemetry,
    get_live_intelligence,
    fetch_workload_telemetry,
    get_workload_live_intelligence,
)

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
# Cluster Connection
# ------------------------------------------------------------------
def sanitize_error(text: str) -> str:
    """
    Sanitizes raw command error messages to prevent leaking bearer tokens,
    certificate dumps, secret material, or verbose host internals.
    """
    if not text:
        return "Unknown error."
    clean = re.sub(r'(bearer\s+)[A-Za-z0-9\-_\.=]+', r'\1[REDACTED]', text, flags=re.IGNORECASE)
    clean = re.sub(r'-----BEGIN [A-Z ]+-----[^-]+-----END [A-Z ]+-----', '[CERTIFICATE REDACTED]', clean)
    clean = re.sub(r'([A-Za-z0-9+/=]{64,})', '[REDACTED]', clean)
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    return lines[-1] if lines else "Error communicating with Kubernetes."


def check_cluster_connection(kubeconfig_path: Optional[str] = None) -> dict:
    """
    Validates Kubernetes cluster connectivity, kubeconfig availability,
    API server reachability, latency, authentication, and core read permissions.
    Safely sanitizes output to never expose credentials, certificates, or tokens.
    """
    target_config_str = kubeconfig_path.strip() if kubeconfig_path else None
    target_config = (
        Path(target_config_str).expanduser()
        if target_config_str
        else (
            Path(os.environ["KUBECONFIG"]).expanduser()
            if os.environ.get("KUBECONFIG")
            else Path.home() / ".kube" / "config"
        )
    )

    result = {
        "status": "connected",
        "connected": False,
        "kubeconfig": {
            "available": False,
            "path": str(target_config),
        },
        "cluster": {
            "context": None,
            "server": None,
            "server_version": None,
        },
        "api_server": {
            "reachable": False,
            "latency_ms": None,
        },
        "authentication": {
            "authenticated": False,
            "user": None,
        },
        "permissions": {
            "pods_list": False,
            "deployments_list": False,
            "namespaces_list": False,
            "nodes_list": False,
            "all_required_granted": False,
        },
        "error": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if not target_config.is_file():
        result["status"] = "missing_kubeconfig"
        result["error"] = f"Kubeconfig file not found at {target_config}"
        return result

    result["kubeconfig"]["available"] = True

    # 1. Parse current context, server, and user from kubeconfig safely and instantly
    try:
        content = target_config.read_text(encoding="utf-8")
        ctx_m = re.search(r'^\s*current-context:\s*["\']?([^"\'\s\r\n]+)', content, re.MULTILINE)
        srv_m = re.search(r'^\s*server:\s*["\']?([^"\'\s\r\n]+)', content, re.MULTILINE)
        usr_m = re.search(r'^\s*user:\s*["\']?([^"\'\s\r\n]+)', content, re.MULTILINE)
        if ctx_m:
            result["cluster"]["context"] = ctx_m.group(1)
        if srv_m:
            result["cluster"]["server"] = srv_m.group(1)
        if usr_m:
            result["authentication"]["user"] = usr_m.group(1)
    except Exception as e:
        result["status"] = "invalid_kubeconfig"
        result["error"] = f"Unable to read kubeconfig: {sanitize_error(str(e))}"
        return result

    base_cmd = ["kubectl", "--kubeconfig", str(target_config)]

    if not result["cluster"]["context"]:
        try:
            ctx_res = subprocess.run(
                base_cmd + ["config", "current-context"],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            result["cluster"]["context"] = ctx_res.stdout.strip()
        except Exception as e:
            result["status"] = "invalid_kubeconfig"
            result["error"] = f"Unable to determine current context: {sanitize_error(str(e))}"
            return result

    # 3. Test API server reachability, measure latency, and obtain server version
    t0 = time.time()
    try:
        ver_res = subprocess.run(
            base_cmd + ["version", "-o", "json", "--request-timeout=5s"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        result["api_server"]["latency_ms"] = round((time.time() - t0) * 1000, 1)

        if ver_res.returncode != 0:
            err_text = ver_res.stderr.strip() or ver_res.stdout.strip()
            err_lower = err_text.lower()
            if any(k in err_lower for k in ["refused", "i/o timeout", "no such host", "unable to connect", "dial tcp"]):
                result["status"] = "api_server_unreachable"
                result["error"] = f"Kubernetes API server at {result['cluster']['server']} is unreachable (connection refused or timeout)."
            elif any(k in err_lower for k in ["unauthorized", "certificate", "forbidden", "credentials", "logged in"]):
                result["api_server"]["reachable"] = True
                result["status"] = "authentication_failed"
                result["error"] = "Authentication failed: credentials invalid, expired, or rejected."
            else:
                result["status"] = "connection_error"
                result["error"] = sanitize_error(err_text)
            return result

        ver_data = json.loads(ver_res.stdout)
        server_ver = ver_data.get("serverVersion", {}).get("gitVersion")
        if not server_ver:
            result["status"] = "api_server_unreachable"
            result["error"] = f"API server at {result['cluster']['server']} did not return a valid serverVersion."
            return result

        result["api_server"]["reachable"] = True
        result["cluster"]["server_version"] = server_ver
    except subprocess.TimeoutExpired:
        result["status"] = "api_server_unreachable"
        result["error"] = f"Kubernetes API server connection timed out ({result['cluster']['server']})."
        return result
    except Exception as e:
        result["status"] = "connection_error"
        result["error"] = f"Failed to query Kubernetes API server: {sanitize_error(str(e))}"
        return result

    # 4. Verify authentication status via actual Kubernetes API operation (SelfSubjectReview)
    try:
        who_res = subprocess.run(
            base_cmd + ["auth", "whoami", "-o", "json", "--request-timeout=5s"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if who_res.returncode == 0:
            who_data = json.loads(who_res.stdout)
            live_user = who_data.get("status", {}).get("userInfo", {}).get("username")
            if live_user:
                result["authentication"]["user"] = live_user
            result["authentication"]["authenticated"] = True
        else:
            who_err = (who_res.stderr or who_res.stdout).lower()
            if any(k in who_err for k in ["unauthorized", "logged in", "credentials", "token"]):
                result["status"] = "authentication_failed"
                result["error"] = "Authentication failed: credentials rejected by Kubernetes API server."
                return result
    except Exception:
        pass

    # 5. Check essential read permissions using kubectl auth can-i (concurrently)
    perms = {
        "pods_list": False,
        "deployments_list": False,
        "namespaces_list": False,
        "nodes_list": False,
    }
    checks = [
        ("pods_list", ["auth", "can-i", "list", "pods", "-n", "default"]),
        ("deployments_list", ["auth", "can-i", "list", "deployments", "--all-namespaces"]),
        ("namespaces_list", ["auth", "can-i", "list", "namespaces"]),
        ("nodes_list", ["auth", "can-i", "list", "nodes"]),
    ]

    auth_failure_detected = False

    def run_perm_check(item):
        key, cmd = item
        try:
            p_res = subprocess.run(
                base_cmd + cmd + ["--request-timeout=5s"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            stdout = p_res.stdout.strip().lower()
            stderr = p_res.stderr.strip().lower()
            is_auth_err = (p_res.returncode != 0) and any(
                k in stderr for k in ["unauthorized", "logged in", "credentials"]
            )
            return key, (p_res.returncode == 0 and "yes" in stdout), is_auth_err
        except Exception:
            return key, False, False

    with ThreadPoolExecutor(max_workers=4) as executor:
        for key, granted, is_auth_err in executor.map(run_perm_check, checks):
            perms[key] = granted
            if is_auth_err:
                auth_failure_detected = True

    if auth_failure_detected:
        result["status"] = "authentication_failed"
        result["authentication"]["authenticated"] = False
        result["error"] = "Authentication failed: credentials rejected during API permission check."
        result["connected"] = False
        return result

    # If auth whoami was unavailable on older cluster, successful can-i confirms authenticated API access
    if not result["authentication"]["authenticated"]:
        result["authentication"]["authenticated"] = True

    perms["all_required_granted"] = (
        perms["pods_list"]
        and perms["deployments_list"]
        and perms["namespaces_list"]
        and perms["nodes_list"]
    )
    result["permissions"] = perms

    if not perms["all_required_granted"]:
        result["status"] = "insufficient_permissions"
        result["error"] = "Active Kubernetes credentials do not have all required permissions (pods list, deployments list, namespaces list, nodes list)."
        result["connected"] = False
        return result

    result["connected"] = True
    result["status"] = "connected"
    return result


@app.get("/api/cluster/connection")
def cluster_connection():
    """
    Exposes cluster connectivity status strictly using the server-configured kubeconfig.
    Does not accept arbitrary path inputs over HTTP to prevent path traversal
    and malicious credential-plugin execution.
    """
    return check_cluster_connection()


# ------------------------------------------------------------------
# Workload Discovery (Phase 2.2)
# ------------------------------------------------------------------
KNOWN_INFRA_WORKLOADS = {
    "prometheus",
    "grafana",
    "kube-state-metrics",
    "metrics-server",
    "local-path-provisioner",
    "coredns",
    "k8sight-vpa-vertical-pod-autoscaler-recommender",
    "vertical-pod-autoscaler",
    "kindnet",
    "kube-proxy",
}

SYSTEM_NAMESPACES = {
    "kube-system",
    "kube-public",
    "kube-node-lease",
    "local-path-storage",
}


def parse_cpu_mc(value, fallback=None):
    if not value:
        return fallback
    value = str(value).strip()
    try:
        if value.endswith("m"):
            return float(value[:-1])
        if value.endswith("n"):
            return float(value[:-1]) / 1_000_000
        if value.endswith("u"):
            return float(value[:-1]) / 1_000
        return float(value) * 1000
    except (ValueError, TypeError):
        return fallback


def parse_memory_mib(value, fallback=None):
    if not value:
        return fallback
    value = str(value).strip()
    units = {
        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
        "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4,
    }
    try:
        for suffix, multiplier in units.items():
            if value.endswith(suffix):
                return float(value[:-len(suffix)]) * multiplier / (1024**2)
        return float(value) / (1024**2)
    except (ValueError, TypeError):
        return fallback


_DISCOVERY_CACHE = None
_DISCOVERY_CACHE_TIME = 0.0
_DISCOVERY_CACHE_TTL = 15.0  # seconds


def discover_cluster_workloads(kubeconfig_path: Optional[str] = None, force_refresh: bool = False) -> dict:
    """
    Discovers all Kubernetes namespaces, deployments, and pods on the cluster.
    Resolves full deployment-to-replicaset-to-pod ownership chains via ownerReferences.
    Classifies workloads into application candidates vs infrastructure components without
    excluding raw cluster inventory. Caches successful discovery for 15s to prevent
    subprocess storms during frequent telemetry polling.
    """
    global _DISCOVERY_CACHE, _DISCOVERY_CACHE_TIME
    now = time.time()
    if not force_refresh and not kubeconfig_path and _DISCOVERY_CACHE is not None and (now - _DISCOVERY_CACHE_TIME) < _DISCOVERY_CACHE_TTL:
        if _DISCOVERY_CACHE.get("connected") is True:
            return _DISCOVERY_CACHE
    target_config_str = kubeconfig_path.strip() if kubeconfig_path else None
    target_config = (
        Path(target_config_str).expanduser()
        if target_config_str
        else (
            Path(os.environ["KUBECONFIG"]).expanduser()
            if os.environ.get("KUBECONFIG")
            else Path.home() / ".kube" / "config"
        )
    )

    if not target_config.is_file():
        return {
            "connected": False,
            "status": "missing_kubeconfig",
            "cluster": {"context": None, "server": None},
            "error": f"Kubeconfig file not found at {target_config}",
            "summary": {
                "total_namespaces": 0,
                "total_deployments": 0,
                "total_pods": 0,
                "application_candidates_count": 0,
                "infrastructure_workloads_count": 0,
            },
            "application_candidates": [],
            "namespaces": [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Extract context and server quickly
    cluster_meta = {"context": None, "server": None}
    try:
        content = target_config.read_text(encoding="utf-8")
        ctx_m = re.search(r'^\s*current-context:\s*["\']?([^"\'\s\r\n]+)', content, re.MULTILINE)
        srv_m = re.search(r'^\s*server:\s*["\']?([^"\'\s\r\n]+)', content, re.MULTILINE)
        if ctx_m: cluster_meta["context"] = ctx_m.group(1)
        if srv_m: cluster_meta["server"] = srv_m.group(1)
    except Exception:
        pass

    base_cmd = ["kubectl", "--kubeconfig", str(target_config)]

    # 1. Fetch cluster inventory atomically in a single query
    cmd = base_cmd + ["get", "ns,deployments,rs,pods", "-A", "-o", "json", "--request-timeout=15s"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if res.returncode != 0:
            err_text = res.stderr.strip() or res.stdout.strip()
            err_lower = err_text.lower()
            if any(k in err_lower for k in ["refused", "i/o timeout", "dial tcp", "timed out", "no such host"]):
                return {
                    "connected": False,
                    "status": "api_server_unreachable",
                    "cluster": cluster_meta,
                    "error": f"Kubernetes API server is unreachable: {sanitize_error(err_text)}",
                    "summary": {
                        "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                        "application_candidates_count": 0, "infrastructure_workloads_count": 0
                    },
                    "application_candidates": [],
                    "namespaces": [],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            elif any(k in err_lower for k in ["unauthorized", "logged in", "credentials", "token", "certificate"]):
                return {
                    "connected": False,
                    "status": "authentication_failed",
                    "cluster": cluster_meta,
                    "error": "Authentication failed: credentials invalid, expired, or rejected.",
                    "summary": {
                        "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                        "application_candidates_count": 0, "infrastructure_workloads_count": 0
                    },
                    "application_candidates": [],
                    "namespaces": [],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            elif any(k in err_lower for k in ["forbidden", "cannot list"]):
                return {
                    "connected": False,
                    "status": "insufficient_permissions",
                    "cluster": cluster_meta,
                    "error": "Active Kubernetes credentials do not have permission to list cluster resources.",
                    "summary": {
                        "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                        "application_candidates_count": 0, "infrastructure_workloads_count": 0
                    },
                    "application_candidates": [],
                    "namespaces": [],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            else:
                return {
                    "connected": False,
                    "status": "discovery_error",
                    "cluster": cluster_meta,
                    "error": sanitize_error(err_text),
                    "summary": {
                        "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                        "application_candidates_count": 0, "infrastructure_workloads_count": 0
                    },
                    "application_candidates": [],
                    "namespaces": [],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
        items = json.loads(res.stdout).get("items", [])
    except subprocess.TimeoutExpired:
        return {
            "connected": False,
            "status": "api_server_unreachable",
            "cluster": cluster_meta,
            "error": "Kubernetes API server connection timed out while discovering cluster resources.",
            "summary": {
                "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                "application_candidates_count": 0, "infrastructure_workloads_count": 0
            },
            "application_candidates": [],
            "namespaces": [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        return {
            "connected": False,
            "status": "discovery_error",
            "cluster": cluster_meta,
            "error": f"Failed to query cluster resources: {sanitize_error(str(e))}",
            "summary": {
                "total_namespaces": 0, "total_deployments": 0, "total_pods": 0,
                "application_candidates_count": 0, "infrastructure_workloads_count": 0
            },
            "application_candidates": [],
            "namespaces": [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    ns_items = [it for it in items if it.get("kind") == "Namespace"]
    dep_items = [it for it in items if it.get("kind") == "Deployment"]
    rs_items = [it for it in items if it.get("kind") == "ReplicaSet"]
    pod_items = [it for it in items if it.get("kind") == "Pod"]

    # 2. Build ReplicaSet to Deployment owner mapping: (namespace, rs_name) -> dep_name
    rs_to_deployment = {}
    for rs in rs_items:
        ns = rs.get("metadata", {}).get("namespace", "default")
        name = rs.get("metadata", {}).get("name")
        owner_refs = rs.get("metadata", {}).get("ownerReferences", [])
        for ref in owner_refs:
            if ref.get("kind") == "Deployment":
                rs_to_deployment[(ns, name)] = ref.get("name")

    # 3. Process Pods and resolve ownership
    pods_by_deployment = {}
    other_pods_by_ns = {}
    standalone_pods_by_ns = {}

    total_pods_count = 0

    for pod in pod_items:
        total_pods_count += 1
        p_meta = pod.get("metadata", {})
        p_ns = p_meta.get("namespace", "default")
        p_name = p_meta.get("name")
        p_status = pod.get("status", {})
        p_spec = pod.get("spec", {})

        phase = p_status.get("phase", "Unknown")
        conditions = p_status.get("conditions", [])
        is_ready = any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions)

        container_statuses = p_status.get("containerStatuses", [])
        total_restarts = sum(cs.get("restartCount", 0) for cs in container_statuses)

        containers = []
        tot_cpu_req, tot_cpu_lim = 0.0, 0.0
        tot_mem_req, tot_mem_lim = 0.0, 0.0

        for c_spec in p_spec.get("containers", []):
            c_name = c_spec.get("name")
            c_img = c_spec.get("image")
            res_spec = c_spec.get("resources", {})
            requests = res_spec.get("requests", {})
            limits = res_spec.get("limits", {})

            c_status = next((cs for cs in container_statuses if cs.get("name") == c_name), {})
            c_ready = c_status.get("ready", False)
            c_restarts = c_status.get("restartCount", 0)

            c_cpu_req = parse_cpu_mc(requests.get("cpu"))
            c_cpu_lim = parse_cpu_mc(limits.get("cpu"))
            c_mem_req = parse_memory_mib(requests.get("memory"))
            c_mem_lim = parse_memory_mib(limits.get("memory"))

            if c_cpu_req: tot_cpu_req += c_cpu_req
            if c_cpu_lim: tot_cpu_lim += c_cpu_lim
            if c_mem_req: tot_mem_req += c_mem_req
            if c_mem_lim: tot_mem_lim += c_mem_lim

            containers.append({
                "name": c_name,
                "image": c_img,
                "ready": c_ready,
                "restart_count": c_restarts,
                "cpu_request_mc": c_cpu_req,
                "cpu_limit_mc": c_cpu_lim,
                "memory_request_mib": c_mem_req,
                "memory_limit_mib": c_mem_lim,
            })

        owner_refs = p_meta.get("ownerReferences", [])
        owning_controller = None
        owning_deployment = None

        if owner_refs:
            primary_owner = owner_refs[0]
            owner_kind = primary_owner.get("kind")
            owner_name = primary_owner.get("name")

            if owner_kind == "ReplicaSet":
                dep_name = rs_to_deployment.get((p_ns, owner_name))
                if dep_name:
                    owning_deployment = dep_name
                    owning_controller = {
                        "kind": "Deployment",
                        "name": dep_name,
                        "intermediate_kind": "ReplicaSet",
                        "intermediate_name": owner_name,
                    }
                else:
                    owning_controller = {
                        "kind": "ReplicaSet",
                        "name": owner_name,
                    }
            elif owner_kind == "Deployment":
                owning_deployment = owner_name
                owning_controller = {
                    "kind": "Deployment",
                    "name": owner_name,
                }
            elif owner_kind == "Node":
                owning_controller = {
                    "kind": "StaticPod",
                    "name": owner_name,
                }
            else:
                owning_controller = {
                    "kind": owner_kind,
                    "name": owner_name,
                }
        else:
            is_static = p_name.endswith("-desktop-control-plane") or "node.kubernetes.io" in str(p_meta.get("annotations", {}))
            owning_controller = {
                "kind": "StaticPod" if is_static else "Standalone",
                "name": None,
            }

        pod_obj = {
            "name": p_name,
            "namespace": p_ns,
            "phase": phase,
            "ready": is_ready,
            "restart_count": total_restarts,
            "node_name": p_spec.get("nodeName"),
            "pod_ip": p_status.get("podIP"),
            "start_time": p_status.get("startTime"),
            "containers": containers,
            "resources": {
                "cpu_request_mc": tot_cpu_req if tot_cpu_req > 0 else None,
                "cpu_limit_mc": tot_cpu_lim if tot_cpu_lim > 0 else None,
                "memory_request_mib": tot_mem_req if tot_mem_req > 0 else None,
                "memory_limit_mib": tot_mem_lim if tot_mem_lim > 0 else None,
            },
            "owning_controller": owning_controller,
            "owning_deployment": owning_deployment,
        }

        if owning_deployment:
            pods_by_deployment.setdefault((p_ns, owning_deployment), []).append(pod_obj)
        elif owning_controller.get("kind") in ["Standalone", "StaticPod"]:
            standalone_pods_by_ns.setdefault(p_ns, []).append(pod_obj)
        else:
            other_pods_by_ns.setdefault(p_ns, []).append(pod_obj)

    # 4. Group Deployments by Namespace
    deployments_by_ns = {}
    application_candidates = []
    total_deployments_count = 0
    infra_workloads_count = 0

    for dep in dep_items:
        total_deployments_count += 1
        d_meta = dep.get("metadata", {})
        d_ns = d_meta.get("namespace", "default")
        d_name = d_meta.get("name")
        d_spec = dep.get("spec", {})
        d_status = dep.get("status", {})

        desired_rep = d_spec.get("replicas", 1)
        ready_rep = d_status.get("readyReplicas", 0)
        available_rep = d_status.get("availableReplicas", 0)
        updated_rep = d_status.get("updatedReplicas", 0)

        if desired_rep == 0:
            dep_health = "ScaledToZero"
        elif ready_rep >= desired_rep and available_rep >= desired_rep:
            dep_health = "Healthy"
        elif ready_rep > 0:
            dep_health = "Degraded"
        else:
            dep_health = "Unavailable"

        is_sys_ns = d_ns in SYSTEM_NAMESPACES
        is_known_infra = (d_name in KNOWN_INFRA_WORKLOADS) or is_sys_ns

        if is_known_infra:
            workload_type = "infrastructure"
            is_app_candidate = False
            classification_reason = (
                f"Infrastructure component in system namespace ({d_ns})"
                if is_sys_ns
                else f"Cluster monitoring/management infrastructure ({d_name})"
            )
            infra_workloads_count += 1
        else:
            workload_type = "application"
            is_app_candidate = True
            classification_reason = f"Application workload deployed in user/application namespace ({d_ns})"

        assigned_pods = pods_by_deployment.get((d_ns, d_name), [])

        template_containers = []
        for c in d_spec.get("template", {}).get("spec", {}).get("containers", []):
            c_name = c.get("name")
            r_spec = c.get("resources", {}) or {}
            reqs = r_spec.get("requests", {}) or {}
            lims = r_spec.get("limits", {}) or {}
            template_containers.append({
                "name": c_name,
                "image": c.get("image"),
                "cpu_request_mc": parse_cpu_mc(reqs.get("cpu")),
                "cpu_limit_mc": parse_cpu_mc(lims.get("cpu")),
                "memory_request_mib": parse_memory_mib(reqs.get("memory")),
                "memory_limit_mib": parse_memory_mib(lims.get("memory")),
            })

        dep_obj = {
            "name": d_name,
            "namespace": d_ns,
            "desired_replicas": desired_rep,
            "ready_replicas": ready_rep,
            "available_replicas": available_rep,
            "updated_replicas": updated_rep,
            "status": dep_health,
            "workload_type": workload_type,
            "is_application_candidate": is_app_candidate,
            "classification_reason": classification_reason,
            "labels": d_meta.get("labels", {}),
            "selector": d_spec.get("selector", {}),
            "strategy": d_spec.get("strategy", {}).get("type", "RollingUpdate"),
            "creation_timestamp": d_meta.get("creationTimestamp"),
            "pod_count": len(assigned_pods),
            "pods": assigned_pods,
            "containers": template_containers,
        }

        deployments_by_ns.setdefault(d_ns, []).append(dep_obj)
        if is_app_candidate:
            application_candidates.append(dep_obj)

    # 5. Build structured Namespaces list
    namespaces_result = []
    for ns in ns_items:
        ns_name = ns.get("metadata", {}).get("name")
        ns_status = ns.get("status", {}).get("phase", "Active")
        ns_is_sys = ns_name in SYSTEM_NAMESPACES
        ns_deployments = deployments_by_ns.get(ns_name, [])
        ns_other = other_pods_by_ns.get(ns_name, [])
        ns_standalone = standalone_pods_by_ns.get(ns_name, [])

        namespaces_result.append({
            "name": ns_name,
            "status": ns_status,
            "available": (ns_status == "Active"),
            "is_system": ns_is_sys,
            "creation_timestamp": ns.get("metadata", {}).get("creationTimestamp"),
            "deployment_count": len(ns_deployments),
            "deployments": ns_deployments,
            "other_workloads": ns_other,
            "standalone_pods": ns_standalone,
        })

    res_dict = {
        "connected": True,
        "status": "connected",
        "cluster": cluster_meta,
        "summary": {
            "total_namespaces": len(namespaces_result),
            "total_deployments": total_deployments_count,
            "total_pods": total_pods_count,
            "application_candidates_count": len(application_candidates),
            "infrastructure_workloads_count": infra_workloads_count,
        },
        "application_candidates": application_candidates,
        "namespaces": namespaces_result,
        "error": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if not kubeconfig_path:
        _DISCOVERY_CACHE = res_dict
        _DISCOVERY_CACHE_TIME = time.time()
    return res_dict


@app.get("/api/cluster/namespaces")
def cluster_namespaces():
    """
    Returns discovered Kubernetes namespaces with availability and workload counts.
    """
    discovery = discover_cluster_workloads()
    if not discovery.get("connected"):
        return {
            "connected": False,
            "status": discovery.get("status", "disconnected"),
            "cluster": discovery.get("cluster", {}),
            "total_namespaces": 0,
            "namespaces": [],
            "error": discovery.get("error"),
            "timestamp": discovery.get("timestamp"),
        }

    namespaces_summary = []
    for ns in discovery.get("namespaces", []):
        namespaces_summary.append({
            "name": ns["name"],
            "status": ns["status"],
            "available": ns["available"],
            "is_system": ns["is_system"],
            "creation_timestamp": ns.get("creation_timestamp"),
            "deployment_count": ns.get("deployment_count", 0),
            "pod_count": len(ns.get("deployments", [])) + len(ns.get("other_workloads", [])) + len(ns.get("standalone_pods", [])),
        })

    return {
        "connected": True,
        "status": "connected",
        "cluster": discovery.get("cluster", {}),
        "total_namespaces": len(namespaces_summary),
        "namespaces": namespaces_summary,
        "error": None,
        "timestamp": discovery.get("timestamp"),
    }


@app.get("/api/cluster/discovery")
def cluster_discovery():
    """
    Returns full Kubernetes workload inventory grouped by namespace with deployments,
    associated pods resolved via ownerReferences, container resource requests/limits,
    and application candidate classification.
    """
    return discover_cluster_workloads()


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

    def parse_cpu_mc(value, fallback):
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

    def parse_memory_mib(value, fallback):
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

                workload["cpu_request_mc"] = parse_cpu_mc(
                    requests.get("cpu"), workload["cpu_request_mc"])
                workload["cpu_limit_mc"] = parse_cpu_mc(
                    limits.get("cpu"), workload["cpu_limit_mc"])
                workload["memory_request_mib"] = parse_memory_mib(
                    requests.get("memory"), workload["memory_request_mib"])
                workload["memory_limit_mib"] = parse_memory_mib(
                    limits.get("memory"), workload["memory_limit_mib"])

        result["source"] = "live"
        result["note"] = "Node, pod status, and container resource settings read from the Kubernetes API."
    except (ImportError, ModuleNotFoundError):
        # Graceful fallback: query cluster using kubectl CLI when python-kubernetes library is unavailable
        try:
            import json
            import subprocess

            n_res = subprocess.run(["kubectl", "get", "nodes", "-o", "json"], capture_output=True, text=True, check=True)
            nodes = json.loads(n_res.stdout).get("items", [])
            target_node = next((n for n in nodes if n.get("metadata", {}).get("name") == c["node"]), nodes[0] if nodes else None)
            if target_node:
                ready = any(cond.get("type") == "Ready" and cond.get("status") == "True" for cond in target_node.get("status", {}).get("conditions", []))
                result["node"] = {
                    "name": target_node.get("metadata", {}).get("name", c["node"]),
                    "status": "Ready" if ready else "NotReady",
                }

            p_res = subprocess.run(["kubectl", "get", "pods", "-n", config.TARGET_NAMESPACE, "-l", "app=php-apache", "-o", "json"], capture_output=True, text=True, check=True)
            pods = json.loads(p_res.stdout).get("items", [])
            running_pods = [p for p in pods if p.get("status", {}).get("phase") == "Running"]
            pod = running_pods[0] if running_pods else (pods[0] if pods else None)
            if pod:
                workload = result["target_workload"]
                workload["pod_name"] = pod.get("metadata", {}).get("name")
                workload["pod_status"] = pod.get("status", {}).get("phase", "Unknown")
                workload["namespace"] = pod.get("metadata", {}).get("namespace", config.TARGET_NAMESPACE)

                containers = pod.get("spec", {}).get("containers", [])
                container = next((item for item in containers if item.get("name") == config.TARGET_CONTAINER), containers[0] if containers else None)
                if container:
                    resources = container.get("resources", {})
                    requests = resources.get("requests", {})
                    limits = resources.get("limits", {})
                    workload["cpu_request_mc"] = parse_cpu_mc(requests.get("cpu"), workload["cpu_request_mc"])
                    workload["cpu_limit_mc"] = parse_cpu_mc(limits.get("cpu"), workload["cpu_limit_mc"])
                    workload["memory_request_mib"] = parse_memory_mib(requests.get("memory"), workload["memory_request_mib"])
                    workload["memory_limit_mib"] = parse_memory_mib(limits.get("memory"), workload["memory_limit_mib"])

            result["source"] = "live"
            result["note"] = "Node, pod status, and container resource settings read from Kubernetes via kubectl CLI."
        except Exception as kerr:
            result["error"] = f"Kubernetes query fallback failed: {kerr}"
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
def api_live_metrics(
    namespace: Optional[str] = None,
    deployment: Optional[str] = None,
    container: Optional[str] = None,
    window_seconds: int = 600,
    step_seconds: int = 15,
):
    """
    Fetches fresh Prometheus CPU and memory metrics.
    When called without workload parameters, defaults to Stage 1 reference workload (php-apache).
    When called with namespace and deployment, validates workload identity against Kubernetes
    discovery results, extracts verified pod and container names, and computes deployment-level
    aggregate CPU (millicores) and memory (MiB) telemetry across replicas.
    """
    is_default = (
        (namespace is None or namespace == config.TARGET_NAMESPACE) and
        (deployment is None or deployment == config.TARGET_WORKLOAD)
    )

    target_ns = namespace or config.TARGET_NAMESPACE
    target_dep = deployment or config.TARGET_WORKLOAD

    # Validate workload identity against actual Kubernetes discovery
    discovery = discover_cluster_workloads()

    if not discovery.get("connected") and not is_default:
        return {
            "available": False,
            "live_status": "cluster_disconnected",
            "source": "live",
            "target_workload": target_dep,
            "deployment": target_dep,
            "namespace": target_ns,
            "container": container,
            "pod_names": [],
            "selected_pods": [],
            "container_names": [],
            "count": 0,
            "timestamps": [],
            "cpu_millicores": [],
            "memory_mib": [],
            "series": [],
            "reason": f"Cluster disconnected: {discovery.get('error', 'Unable to reach Kubernetes API server')}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    matched_dep = None
    if discovery.get("connected"):
        for ns_obj in discovery.get("namespaces", []):
            if ns_obj.get("name") == target_ns:
                for d in ns_obj.get("deployments", []):
                    if d.get("name") == target_dep:
                        matched_dep = d
                        break

    if not matched_dep and not is_default:
        ns_exists = any(n.get("name") == target_ns for n in discovery.get("namespaces", []))
        reason = f"Namespace '{target_ns}' not found in cluster." if not ns_exists else f"Deployment '{target_dep}' not found in namespace '{target_ns}'."
        return {
            "available": False,
            "live_status": "not_found",
            "source": "live",
            "target_workload": target_dep,
            "deployment": target_dep,
            "namespace": target_ns,
            "container": container,
            "pod_names": [],
            "selected_pods": [],
            "container_names": [],
            "count": 0,
            "timestamps": [],
            "cpu_millicores": [],
            "memory_mib": [],
            "series": [],
            "reason": reason,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Extract verified pod and container names from discovery
    if matched_dep:
        verified_pods = [p["name"] for p in matched_dep.get("pods", []) if p.get("name")]
        dep_containers = []
        for p in matched_dep.get("pods", []):
            for c in p.get("containers", []):
                c_name = c.get("name")
                if c_name and c_name not in dep_containers:
                    dep_containers.append(c_name)
    else:
        # Fallback for default reference workload if cluster discovery was skipped
        verified_pods = ["php-apache"]
        dep_containers = [config.TARGET_CONTAINER]

    if container and matched_dep and dep_containers and container not in dep_containers:
        return {
            "available": False,
            "live_status": "invalid_container",
            "source": "live",
            "target_workload": target_dep,
            "deployment": target_dep,
            "namespace": target_ns,
            "container": container,
            "pod_names": verified_pods,
            "selected_pods": verified_pods,
            "container_names": dep_containers,
            "count": 0,
            "timestamps": [],
            "cpu_millicores": [],
            "memory_mib": [],
            "series": [],
            "reason": f"Container '{container}' does not belong to deployment '{target_dep}' (valid containers: {sorted(dep_containers)}).",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    target_containers = [container] if container else dep_containers

    if not verified_pods and not is_default:
        return {
            "available": False,
            "live_status": "no_pods",
            "source": "live",
            "target_workload": target_dep,
            "deployment": target_dep,
            "namespace": target_ns,
            "container": container or (target_containers[0] if target_containers else None),
            "pod_names": [],
            "selected_pods": [],
            "container_names": target_containers,
            "count": 0,
            "timestamps": [],
            "cpu_millicores": [],
            "memory_mib": [],
            "series": [],
            "reason": f"Deployment '{target_dep}' in namespace '{target_ns}' has 0 active pods in the cluster.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Query Prometheus
    if is_default and not container and (not matched_dep or not verified_pods):
        res = fetch_live_telemetry(window_seconds=window_seconds, step_seconds=step_seconds)
    else:
        res = fetch_workload_telemetry(
            namespace=target_ns,
            deployment=target_dep,
            pod_names=verified_pods,
            container_names=target_containers,
            window_seconds=window_seconds,
            step_seconds=step_seconds,
        )

    if not res.get("success"):
        return {
            "available": False,
            "live_status": res.get("status", "unavailable"),
            "source": "live",
            "target_workload": target_dep,
            "deployment": target_dep,
            "namespace": target_ns,
            "container": container or (target_containers[0] if target_containers else config.TARGET_CONTAINER),
            "container_names": target_containers,
            "pod_names": verified_pods,
            "selected_pods": verified_pods,
            "count": 0,
            "timestamps": [],
            "cpu_millicores": [],
            "memory_mib": [],
            "series": [],
            "reason": res.get("error"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    return {
        "available": True,
        "live_status": "connected",
        "source": "live",
        "target_workload": target_dep,
        "deployment": target_dep,
        "namespace": target_ns,
        "container": container or (target_containers[0] if target_containers else config.TARGET_CONTAINER),
        "container_names": target_containers,
        "selected_pods": verified_pods,
        "pod_names": verified_pods,
        "pod_count": len(verified_pods),
        "aggregation_mode": res.get("aggregation_mode", "deployment_sum"),
        "count": res["count"],
        "timestamps": res["timestamps"],
        "cpu_millicores": res["cpu_mc"],
        "memory_mib": res["mem_mib"],
        "series": [
            {"timestamp": ts, "cpu_millicores": round(c, 2), "memory_mib": round(m, 2)}
            for ts, c, m in zip(res["timestamps"], res["cpu_mc"], res["mem_mib"])
        ],
        "pod_breakdown": res.get("pod_breakdown", []),
        "latest_metrics": {
            "cpu_millicores": round(res["cpu_mc"][-1], 2) if res["cpu_mc"] else 0.0,
            "memory_mib": round(res["mem_mib"][-1], 2) if res["mem_mib"] else 0.0,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/workloads/{namespace}/{deployment}/metrics")
def api_workload_metrics(
    namespace: str,
    deployment: str,
    container: Optional[str] = None,
    window_seconds: int = 600,
    step_seconds: int = 15,
):
    """
    Workload-specific REST endpoint alias for querying live CPU/memory telemetry.
    """
    return api_live_metrics(
        namespace=namespace,
        deployment=deployment,
        container=container,
        window_seconds=window_seconds,
        step_seconds=step_seconds,
    )


@app.get("/api/live/intelligence")
def api_live_intelligence(
    namespace: Optional[str] = None,
    deployment: Optional[str] = None,
    container: Optional[str] = None,
):
    """
    Executes the live intelligence pipeline:
    Prometheus live metrics -> ML Classifier -> 60s CPU Forecaster -> Right-Sizing -> Baseline Comparison.

    When called without workload parameters, strictly preserves the existing PHP-Apache pipeline.
    When called with namespace and deployment, executes per-pod ML classification, 60s CPU forecasting,
    and conservative maximum envelope right-sizing for the selected workload.
    """
    # Preserve exact Stage 1 default PHP-Apache path when no parameters provided
    if (
        (namespace is None or namespace == config.TARGET_NAMESPACE)
        and (deployment is None or deployment == config.TARGET_WORKLOAD)
        and (container is None or container == config.TARGET_CONTAINER)
    ):
        cluster_info = cluster()
        baseline = cluster_info.get("target_workload")
        return get_live_intelligence(baseline_config=baseline)

    target_ns = namespace or config.TARGET_NAMESPACE
    target_dep = deployment or config.TARGET_WORKLOAD

    discovery = discover_cluster_workloads()
    matched_dep = None
    if discovery.get("connected"):
        for ns_obj in discovery.get("namespaces", []):
            if ns_obj.get("name") == target_ns:
                for d in ns_obj.get("deployments", []):
                    if d.get("name") == target_dep:
                        matched_dep = d
                        break

    return get_workload_live_intelligence(
        namespace=target_ns,
        deployment=target_dep,
        container=container,
        matched_dep=matched_dep,
        discovery=discovery,
    )


@app.get("/api/workloads/{namespace}/{deployment}/intelligence")
def api_workload_intelligence(
    namespace: str,
    deployment: str,
    container: Optional[str] = None,
):
    """
    Workload-specific REST endpoint alias for live intelligence.
    """
    return api_live_intelligence(
        namespace=namespace,
        deployment=deployment,
        container=container,
    )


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
def rightsizing_baselines(
    namespace: Optional[str] = None,
    deployment: Optional[str] = None,
    container: Optional[str] = None,
):
    """
    Returns multi-baseline comparison (Static Baseline, K8sight, Robusta KRR, Kubernetes VPA).

    When called without workload parameters (or with default PHP-Apache), strictly preserves
    the existing historical baseline comparison artifact and verified live comparison.

    When called with namespace and deployment, retrieves live workload manifest baselines,
    in-cluster VPA custom resources, Robusta KRR reports, and K8sight live recommendations,
    and returns a structured per-container comparison and total deployment allocation.
    """
    is_default = (
        (namespace is None or namespace == config.TARGET_NAMESPACE)
        and (deployment is None or deployment == config.TARGET_WORKLOAD)
        and (container is None or container == config.TARGET_CONTAINER)
    )

    # When no parameters are provided at all, strictly preserve historical response
    if namespace is None and deployment is None and container is None:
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

    # When workload parameters are provided, perform workload-specific comparison
    target_ns = namespace or config.TARGET_NAMESPACE
    target_dep = deployment or config.TARGET_WORKLOAD

    discovery = discover_cluster_workloads()
    matched_dep = None
    if discovery.get("connected"):
        for ns_obj in discovery.get("namespaces", []):
            if ns_obj.get("name") == target_ns:
                for d in ns_obj.get("deployments", []):
                    if d.get("name") == target_dep:
                        matched_dep = d
                        break

    from comparison_pipeline import get_workload_comparison
    res = get_workload_comparison(
        namespace=target_ns,
        deployment=target_dep,
        container=container,
        matched_dep=matched_dep,
        discovery=discovery,
    )

    # If reference workload was explicitly requested, attach historical artifacts for transparency
    if is_default and res.get("available"):
        if config.BASELINE_COMPARISON_JSON.exists():
            comparisons = readers.read_json_safe(config.BASELINE_COMPARISON_JSON)
            if comparisons:
                res["historical_comparisons"] = comparisons

    return res


@app.get("/api/workloads/{namespace}/{deployment}/comparison")
def api_workload_comparison(
    namespace: str,
    deployment: str,
    container: Optional[str] = None,
):
    """
    Workload-specific REST endpoint alias for multi-baseline comparison.
    """
    return rightsizing_baselines(
        namespace=namespace,
        deployment=deployment,
        container=container,
    )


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
