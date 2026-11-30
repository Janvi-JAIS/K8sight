"""Run one parameterized K8sight experiment and archive its evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from experiment_kit.generators.config import LOAD_LEVELS, PATTERNS, WorkloadConfig


ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = ROOT / "run_records"
PYTHON = ROOT / ".venv" / "bin" / "python"
GENERATOR = ROOT / "experiment_kit" / "generators" / "locustfile.py"
TARGET_URL = "http://127.0.0.1:18080"
PROMETHEUS_URL = "http://127.0.0.1:19091"
NAMESPACE = "default"
CONTAINER = "hpa-example"
DEFAULT_NAMESPACE = "default"
DEFAULT_CONTAINER = "hpa-example"
DEFAULT_POD_SELECTOR = "app=php-apache"
DEFAULT_TARGET_PATH = "/"
BASELINE_SECONDS = 120
COOLDOWN_SECONDS = 180
STEP_SECONDS = 15
SCRAPE_SECONDS = 15
LOOKBACK_SECONDS = 60
CPU_OBSERVATION_MAX_AGE_SECONDS = 30
CPU_FRESHNESS_STEP_SECONDS = 5
RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")


def epoch_now() -> int:
    return int(time.time())


def utc_at(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_json(path: Path, document: dict) -> None:
    """Write a new JSON file exclusively, or atomically update its own file."""
    encoded = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if path.exists():
        temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        with temp_path.open("x", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    else:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(encoded)


def validate_run_id(value: str) -> str:
    if not RUN_ID_RE.fullmatch(value) or value.startswith("launcher-test"):
        raise ValueError("run_id must be a safe lowercase ID and cannot be a launcher-test ID")
    return value


def validate_config(args: argparse.Namespace) -> WorkloadConfig:
    validate_run_id(args.run_id)
    if args.target_url != TARGET_URL:
        raise ValueError(f"target URL must be the port-forward endpoint {TARGET_URL}")
    custom_params: dict[str, Any] = {}
    if getattr(args, "custom_spike_users", None) is not None:
        if args.pattern != "spike":
            raise ValueError("--custom-spike-users is only supported when --pattern is 'spike'")
        if args.custom_spike_users <= 0:
            raise ValueError("--custom-spike-users must be a positive integer")
        custom_params["spike_users"] = args.custom_spike_users
    if getattr(args, "custom_random_spike_max", None) is not None:
        if args.pattern != "random_spike":
            raise ValueError("--custom-random-spike-max is only supported when --pattern is 'random_spike'")
        if args.custom_random_spike_max <= 0:
            raise ValueError("--custom-random-spike-max must be a positive integer")
        min_users = 4
        if args.custom_random_spike_max < min_users:
            raise ValueError(
                f"--custom-random-spike-max ({args.custom_random_spike_max}) cannot be below "
                f"the configured minimum ({min_users})"
            )
        custom_params["spike_user_range"] = [min_users, args.custom_random_spike_max]
    config = WorkloadConfig(
        run_id=args.run_id,
        pattern=args.pattern,
        load_level=args.load_level,
        replicate=args.replicate,
        random_seed=args.seed,
        duration_seconds=args.duration,
        target_host=TARGET_URL,
        custom_params=custom_params,
    )
    config.validate()
    return config


def validate_target_path(path: str) -> str:
    if not path or not isinstance(path, str):
        return DEFAULT_TARGET_PATH
    path = path.strip()
    if not path:
        return DEFAULT_TARGET_PATH
    if not path.startswith("/"):
        path = "/" + path
    if any(c in path for c in " \t\r\n"):
        raise ValueError(f"Invalid target path: {path!r} contains whitespace or control characters")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--pattern", choices=PATTERNS, required=True)
    parser.add_argument("--load-level", choices=LOAD_LEVELS, required=True)
    parser.add_argument("--replicate", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--duration", type=int, required=True)
    parser.add_argument("--target-url", default=TARGET_URL)
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    parser.add_argument("--container", default=DEFAULT_CONTAINER)
    parser.add_argument("--pod-selector", default=DEFAULT_POD_SELECTOR)
    parser.add_argument("--target-path", default=DEFAULT_TARGET_PATH)
    parser.add_argument("--custom-spike-users", type=int, default=None,
                        help="Optional override for spike concurrency (e.g. 8 for safety experiment)")
    parser.add_argument("--custom-random-spike-max", type=int, default=None,
                        help="Optional override for maximum random-spike concurrency (e.g. 8 for safety experiment)")
    return parser


def cpu_limit_millicores(value: str) -> float:
    value = str(value)
    if value.endswith("m"):
        return float(value[:-1])
    if value.endswith("u"):
        return float(value[:-1]) / 1000
    if value.endswith("n"):
        return float(value[:-1]) / 1_000_000
    return float(value) * 1000


def calculate_required_headroom(limit_m: float) -> float:
    """Calculate required CPU headroom based on configured CPU limit.

    Policy:
    - For limits >= 300m: retain existing 300m headroom requirement exactly.
    - For limits < 300m: require at least 50% of configured limit as headroom (e.g. 100m for 200m limit).
    """
    if not math.isfinite(limit_m) or limit_m <= 0:
        raise RuntimeError("CPU safety gate failed: CPU limit must be positive and finite")
    if limit_m >= 300.0:
        return 300.0
    return limit_m * 0.5


def enforce_cpu_headroom(cpu_cores: float, cpu_limit: str) -> float:
    try:
        limit_m = cpu_limit_millicores(cpu_limit)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("CPU safety gate failed: observed CPU limit is invalid") from exc
    if not math.isfinite(limit_m) or limit_m <= 0:
        raise RuntimeError(f"CPU safety gate failed: invalid CPU limit '{cpu_limit}'")
    if not math.isfinite(cpu_cores) or cpu_cores < 0:
        raise RuntimeError(f"CPU safety gate failed: invalid observed CPU value {cpu_cores}")

    required_headroom_m = calculate_required_headroom(limit_m)
    observed_m = cpu_cores * 1000.0
    headroom_m = limit_m - observed_m

    if headroom_m < required_headroom_m:
        if limit_m >= 300.0:
            raise RuntimeError(
                f"CPU safety gate failed: observed {observed_m:.1f}m against "
                f"{cpu_limit}; at least 300m headroom is required"
            )
        else:
            raise RuntimeError(
                f"CPU safety gate failed: observed {observed_m:.1f}m against "
                f"{cpu_limit}; at least {required_headroom_m:.1f}m (50% of limit) headroom is required"
            )
    return limit_m


def command_environment(config: WorkloadConfig, base: dict[str, str] | None = None,
                        target_path: str = DEFAULT_TARGET_PATH) -> dict[str, str]:
    target_path = validate_target_path(target_path)
    env = dict(os.environ if base is None else base)
    env.pop("K8SIGHT_CUSTOM_PARAMS", None)
    env.update({
        "K8SIGHT_RUN_ID": config.run_id,
        "K8SIGHT_PATTERN": config.pattern,
        "K8SIGHT_LOAD_LEVEL": config.load_level,
        "K8SIGHT_REPLICATE": str(config.replicate),
        "K8SIGHT_SEED": str(config.random_seed),
        "K8SIGHT_DURATION": str(config.duration_seconds),
        "K8SIGHT_TARGET_HOST": TARGET_URL,
        "K8SIGHT_TARGET_PATH": target_path,
        "K8SIGHT_DRY_RUN": "0",
    })
    if config.custom_params:
        env["K8SIGHT_CUSTOM_PARAMS"] = json.dumps(config.custom_params, sort_keys=True)
    return env


def locust_command(run_dir: Path, config: WorkloadConfig) -> list[str]:
    return [
        str(PYTHON), "-m", "locust", "-f", str(GENERATOR), "--headless",
        "--host", TARGET_URL, "--run-time", f"{config.duration_seconds}s",
        "--csv", str(run_dir / "locust"), "--csv-full-history",
        "--logfile", str(run_dir / "locust.log"), "--only-summary",
    ]


def run_command(command: list[str], timeout: int = 90) -> str:
    completed = subprocess.run(
        command, cwd=ROOT, text=True, capture_output=True, timeout=timeout,
        check=False,
    )
    if completed.returncode:
        raise RuntimeError(
            f"Command failed ({completed.returncode}): {' '.join(command)}: "
            f"{completed.stderr.strip()}"
        )
    return completed.stdout


def kubectl_target(namespace: str = DEFAULT_NAMESPACE, selector: str = DEFAULT_POD_SELECTOR,
                   container: str = DEFAULT_CONTAINER) -> dict:
    raw = run_command([
        "kubectl", "get", "pods", "-n", namespace, "-l", selector, "-o", "json",
    ])
    pods = json.loads(raw).get("items", [])
    candidates = []
    for pod in pods:
        status = pod.get("status", {})
        target_status = next((item for item in status.get("containerStatuses", [])
                              if item.get("name") == container and item.get("ready")), None)
        if status.get("phase") == "Running" and target_status:
            candidates.append((pod, target_status))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected exactly one Ready target Pod; found {len(candidates)}")
    pod, status = candidates[0]
    spec = next((item for item in pod.get("spec", {}).get("containers", [])
                 if item.get("name") == container), None)
    if spec is None:
        raise RuntimeError("Target container is absent from the Pod specification")
    return {
        "name": pod["metadata"]["name"],
        "uid": pod["metadata"]["uid"],
        "container_id": status["containerID"],
        "ready": status.get("ready") is True,
        "restart_count": status.get("restartCount"),
        "resources": spec.get("resources", {}),
        "image": spec.get("image"),
        "node": pod.get("spec", {}).get("nodeName"),
        "namespace": namespace,
        "container": container,
    }


def observe_cpu(pod_name: str, container_id: str, pod_uid: str,
                namespace: str = DEFAULT_NAMESPACE,
                container: str = DEFAULT_CONTAINER) -> dict:
    requested_epoch = epoch_now()
    selector = (
        f'container_cpu_usage_seconds_total{{namespace="{namespace}",'
        f'pod="{pod_name}",container="{container}"}}'
    )
    query = urlencode({"query": f"rate({selector}[1m])", "time": requested_epoch})
    with urlopen(f"{PROMETHEUS_URL}/api/v1/query?{query}", timeout=5) as response:
        cpu_document = json.loads(response.read().decode("utf-8"))

    freshness_query = urlencode({
        "query": f"timestamp({selector})",
        "start": requested_epoch - CPU_OBSERVATION_MAX_AGE_SECONDS,
        "end": requested_epoch,
        "step": CPU_FRESHNESS_STEP_SECONDS,
    })
    with urlopen(
        f"{PROMETHEUS_URL}/api/v1/query_range?{freshness_query}", timeout=5
    ) as response:
        freshness_document = json.loads(response.read().decode("utf-8"))
    return parse_cpu_observation(
        cpu_document, freshness_document, pod_name, container_id, pod_uid,
        requested_epoch, namespace=namespace, container=container,
    )


def validate_cpu_series_identity(labels: dict, pod_name: str, container_id: str,
                                 pod_uid: str, namespace: str = DEFAULT_NAMESPACE,
                                 container: str = DEFAULT_CONTAINER) -> None:
    if not pod_name or not container_id or not pod_uid:
        raise RuntimeError("CPU safety metric cannot be matched without Pod/container identity")
    if any(labels.get(key) != value for key, value in {
        "namespace": namespace, "pod": pod_name, "container": container,
    }.items()):
        raise RuntimeError("CPU safety metric labels do not match the target container")
    runtime_id = container_id.rsplit("://", 1)[-1]
    cgroup_id = labels.get("id", "")
    container_matches = bool(runtime_id) and (
        labels.get("name") == runtime_id or runtime_id in cgroup_id
    )
    normalized_uid = pod_uid.replace("-", "").lower()
    normalized_cgroup = cgroup_id.replace("-", "").replace("_", "").lower()
    pod_uid_matches = not cgroup_id or normalized_uid in normalized_cgroup
    if not container_matches or not pod_uid_matches:
        raise RuntimeError("CPU safety metric does not identify the observed Pod/container")


def parse_cpu_observation(cpu_document: dict, freshness_document: dict,
                          pod_name: str, container_id: str, pod_uid: str,
                          requested_epoch: int, namespace: str = DEFAULT_NAMESPACE,
                          container: str = DEFAULT_CONTAINER) -> dict:
    cpu_results = cpu_document.get("data", {}).get("result", [])
    if cpu_document.get("status") != "success" or len(cpu_results) != 1:
        raise RuntimeError("CPU safety metric could not be verified uniquely")
    cpu_series = cpu_results[0]
    validate_cpu_series_identity(cpu_series.get("metric", {}), pod_name, container_id, pod_uid,
                                 namespace=namespace, container=container)
    cpu_value = cpu_series.get("value", [])
    if len(cpu_value) != 2:
        raise RuntimeError("CPU safety metric returned no usable observation")
    cpu_cores = float(cpu_value[1])
    if not math.isfinite(cpu_cores) or cpu_cores < 0:
        raise RuntimeError("CPU safety metric returned an invalid CPU value")

    data = freshness_document.get("data", {})
    fresh_results = data.get("result", [])
    if (freshness_document.get("status") != "success"
            or data.get("resultType") != "matrix" or len(fresh_results) != 1):
        raise RuntimeError("CPU source-sample timestamps could not be verified uniquely")
    fresh_series = fresh_results[0]
    fresh_labels = fresh_series.get("metric", {})
    validate_cpu_series_identity(fresh_labels, pod_name, container_id, pod_uid,
                                 namespace=namespace, container=container)
    if fresh_labels != cpu_series.get("metric", {}):
        raise RuntimeError("CPU and freshness queries returned different series identities")
    values = fresh_series.get("values", [])
    if not values:
        raise RuntimeError("CPU source-sample timestamp query returned no samples")
    source_epochs = []
    for pair in values:
        if not isinstance(pair, list) or len(pair) != 2:
            raise RuntimeError("CPU source-sample timestamp query returned malformed data")
        evaluation_epoch = float(pair[0])
        source_epoch = float(pair[1])
        if (not math.isfinite(evaluation_epoch) or not math.isfinite(source_epoch)
                or evaluation_epoch > requested_epoch or source_epoch > evaluation_epoch):
            raise RuntimeError("CPU source-sample timestamp is invalid")
        source_epochs.append(source_epoch)
    newest_source_epoch = max(source_epochs)
    source_age = requested_epoch - newest_source_epoch
    if source_age < 0 or source_age > CPU_OBSERVATION_MAX_AGE_SECONDS:
        raise RuntimeError("CPU source samples are stale or have an invalid timestamp")
    return {
        "cpu_cores": cpu_cores,
        "source_sample_epoch": newest_source_epoch,
        "source_sample_utc": utc_at(int(newest_source_epoch)),
        "source_sample_age_seconds": source_age,
        "freshness_checked_at_epoch": requested_epoch,
        "freshness_checked_at_utc": utc_at(requested_epoch),
        "freshness_range_start_epoch": requested_epoch - CPU_OBSERVATION_MAX_AGE_SECONDS,
        "freshness_range_end_epoch": requested_epoch,
        "freshness_step_seconds": CPU_FRESHNESS_STEP_SECONDS,
        "series_labels": fresh_labels,
    }


def run_locust(command: list[str], env: dict[str, str], run_dir: Path,
               timeout: int) -> int:
    stdout_path = run_dir / "locust_stdout.log"
    stderr_path = run_dir / "locust_stderr.log"
    with stdout_path.open("x", encoding="utf-8") as stdout, \
         stderr_path.open("x", encoding="utf-8") as stderr:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=stdout, stderr=stderr)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise RuntimeError(f"Locust exceeded timeout of {timeout}s")


def create_run_directory(path: Path) -> None:
    path.mkdir(parents=False, exist_ok=False)


def verify_same_target(expected: dict, actual: dict) -> None:
    if actual.get("ready") is not True:
        raise RuntimeError("Target container is no longer Ready")
    if (actual.get("uid"), actual.get("container_id")) != (
        expected.get("uid"), expected.get("container_id")
    ):
        raise RuntimeError("Target Pod UID or container ID changed")
    expected_limit = expected.get("resources", {}).get("limits", {}).get("cpu")
    actual_limit = actual.get("resources", {}).get("limits", {}).get("cpu")
    if not expected_limit or actual_limit != expected_limit:
        raise RuntimeError("Target Pod CPU limit changed or is missing")


def record_boundary(boundaries: dict, name: str, epoch: int) -> None:
    boundaries[f"{name}_epoch"] = epoch
    boundaries[f"{name}_utc"] = utc_at(epoch)


def run_preload_cpu_gate(expected_target: dict, metadata: dict,
                         namespace: str = DEFAULT_NAMESPACE,
                         selector: str = DEFAULT_POD_SELECTOR,
                         container: str = DEFAULT_CONTAINER) -> dict:
    """Recheck target identity and CPU headroom immediately before Locust."""
    started_epoch = epoch_now()
    gate = {
        "stage": "immediately_before_locust",
        "started_at_epoch": started_epoch,
        "started_at_utc": utc_at(started_epoch),
        "passed": False,
    }
    try:
        current = kubectl_target(namespace=namespace, selector=selector, container=container)
        verify_same_target(expected_target, current)
        observation = observe_cpu(
            current["name"], current["container_id"], current["uid"],
            namespace=namespace, container=container,
        )
        cpu = observation["cpu_cores"]
        limit = current.get("resources", {}).get("limits", {}).get("cpu")
        if limit is None:
            raise RuntimeError("Target Pod CPU limit is missing; refusing to start load")
        limit_m = cpu_limit_millicores(limit)
        required_headroom_m = calculate_required_headroom(limit_m)
        gate.update({
            "pod": current["name"],
            "pod_uid": current["uid"],
            "container_id": current["container_id"],
            "cpu_observed_cores": cpu,
            "cpu_limit": limit,
            "required_headroom_millicores": required_headroom_m,
            "sample_observed_at_utc": observation["source_sample_utc"],
            "freshness_evidence": observation,
        })
        headroom_m = limit_m - cpu * 1000
        if math.isfinite(limit_m) and math.isfinite(headroom_m):
            gate["cpu_limit_millicores"] = limit_m
            gate["cpu_headroom_millicores"] = headroom_m
        enforce_cpu_headroom(cpu, limit)
        gate["passed"] = True
        return gate
    except Exception as exc:
        gate["failure"] = str(exc)
        raise
    finally:
        gate["finished_at_utc"] = utc_at(epoch_now())
        metadata.setdefault("cpu_safety_checks", []).append(gate)


def persist_failure(metadata: dict, metadata_path: Path, original_error: Exception) -> None:
    metadata["status"] = "failed"
    metadata["failure"] = {"error": str(original_error), "observed_at_utc": utc_at(epoch_now())}
    try:
        atomic_json(metadata_path, metadata)
    except OSError as metadata_error:
        metadata["metadata_update_error"] = str(metadata_error)
        failure_path = metadata_path.with_name("failure.json")
        try:
            with failure_path.open("x", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2, sort_keys=True)
                stream.write("\n")
        except OSError as failure_error:
            print(f"Could not preserve failure record: {failure_error}", file=sys.stderr)
        print(f"Could not update run metadata: {metadata_error}", file=sys.stderr)


def run_experiment(config: WorkloadConfig, *, runs_dir: Path = RUNS_DIR,
                   baseline_seconds: int = BASELINE_SECONDS,
                   cooldown_seconds: int = COOLDOWN_SECONDS,
                   namespace: str = DEFAULT_NAMESPACE,
                   container: str = DEFAULT_CONTAINER,
                   pod_selector: str = DEFAULT_POD_SELECTOR,
                   target_path: str = DEFAULT_TARGET_PATH) -> int:
    target_path = validate_target_path(target_path)
    run_dir = runs_dir / config.run_id
    create_run_directory(run_dir)
    metadata_path = run_dir / "experiment_metadata.json"
    metadata = {
        "run_id": config.run_id,
        "run_type": "experiment",
        "training_eligible": False,
        "training_acceptance_status": "pending_schema_validation_and_dataset_acceptance",
        "status": "preflight",
        "pattern": config.pattern,
        "load_level": config.load_level,
        "replicate": config.replicate,
        "seed": config.random_seed,
        "duration_seconds": config.duration_seconds,
        "target_url": TARGET_URL,
        "target_path": target_path,
        "namespace": namespace,
        "container": container,
        "pod_selector": pod_selector,
        "generator": str(GENERATOR.relative_to(ROOT)),
        "generator_sha256": None,
        "events": [],
    }
    if config.custom_params:
        metadata["custom_params"] = dict(config.custom_params)
        if "spike_users" in config.custom_params:
            metadata["spike_users"] = config.custom_params["spike_users"]
            metadata["training_eligible"] = False
            metadata["note"] = "Preliminary safety experiment, not the canonical benchmark."
        if "spike_user_range" in config.custom_params:
            metadata["spike_user_range"] = list(config.custom_params["spike_user_range"])
            metadata["training_eligible"] = False
            metadata["note"] = "Preliminary safety experiment, not the canonical benchmark."
    atomic_json(metadata_path, metadata)
    try:
        if not PYTHON.is_file() or not GENERATOR.is_file():
            raise RuntimeError("Expected project Python or parameterized generator is missing")
        metadata["generator_sha256"] = hashlib.sha256(GENERATOR.read_bytes()).hexdigest()
        atomic_json(metadata_path, metadata)
        before = kubectl_target(namespace=namespace, selector=pod_selector, container=container)
        observation = observe_cpu(before["name"], before["container_id"], before["uid"],
                                  namespace=namespace, container=container)
        cpu = observation["cpu_cores"]
        verify_same_target(before, kubectl_target(namespace=namespace, selector=pod_selector, container=container))
        limits = before["resources"].get("limits", {})
        if limits.get("cpu") is None:
            raise RuntimeError("Target Pod CPU limit is missing; refusing to start load")
        limit_m = cpu_limit_millicores(limits["cpu"])
        required_headroom_m = calculate_required_headroom(limit_m)
        enforce_cpu_headroom(cpu, limits["cpu"])
        metadata["cpu_safety_checks"] = [{
            "stage": "preflight_before_baseline",
            "passed": True,
            "sample_observed_at_utc": observation["source_sample_utc"],
            "freshness_evidence": observation,
            "cpu_observed_cores": cpu,
            "cpu_limit": limits["cpu"],
            "cpu_limit_millicores": limit_m,
            "cpu_headroom_millicores": limit_m - cpu * 1000,
            "required_headroom_millicores": required_headroom_m,
        }]
        metadata.update({
            "pod": before,
            "cpu_observation_cores": cpu,
            "cpu_limit_millicores": limit_m,
            "required_cpu_headroom_millicores": required_headroom_m,
        })

        collection_start_epoch = epoch_now()
        metadata["boundaries"] = {}
        record_boundary(metadata["boundaries"], "baseline_start", collection_start_epoch)
        record_boundary(metadata["boundaries"], "collection_start", collection_start_epoch)
        metadata["events"].append({
            "event": "baseline_started", "observed_at_utc": utc_at(collection_start_epoch),
        })
        metadata["status"] = "baseline"
        atomic_json(metadata_path, metadata)
        time.sleep(baseline_seconds)

        baseline_end_epoch = epoch_now()
        record_boundary(metadata["boundaries"], "baseline_end", baseline_end_epoch)
        preload_gate = run_preload_cpu_gate(
            before, metadata, namespace=namespace, selector=pod_selector, container=container
        )
        run_start_epoch = epoch_now()
        record_boundary(metadata["boundaries"], "run_start", run_start_epoch)
        metadata["preload_cpu_gate"] = preload_gate
        metadata["status"] = "running"
        metadata["events"].append({"event": "locust_started", "observed_at_utc": utc_at(run_start_epoch)})
        atomic_json(metadata_path, metadata)
        exit_code = run_locust(
            locust_command(run_dir, config), command_environment(config, target_path=target_path), run_dir,
            timeout=config.duration_seconds + 120,
        )
        workload_end_epoch = epoch_now()
        metadata["locust_exit_code"] = exit_code
        record_boundary(metadata["boundaries"], "workload_end", workload_end_epoch)
        record_boundary(metadata["boundaries"], "locust_shutdown", workload_end_epoch)
        record_boundary(metadata["boundaries"], "cooldown_start", workload_end_epoch)
        metadata["status"] = "cooldown"
        atomic_json(metadata_path, metadata)
        time.sleep(cooldown_seconds)
        cooldown_end_epoch = epoch_now()
        record_boundary(metadata["boundaries"], "cooldown_end", cooldown_end_epoch)
        atomic_json(metadata_path, metadata)

        after = kubectl_target(namespace=namespace, selector=pod_selector, container=container)
        verify_same_target(before, after)

        collection_end_epoch = epoch_now()
        record_boundary(metadata["boundaries"], "collection_end", collection_end_epoch)
        atomic_json(metadata_path, metadata)
        collector_command = [
            str(PYTHON), "-m", "experiment_kit.collector.live_collector",
            "--prometheus-url", PROMETHEUS_URL, "--namespace", namespace,
            "--pod", before["name"], "--container", container,
            "--start-epoch", str(collection_start_epoch),
            "--end-epoch", str(collection_end_epoch),
            "--step", str(STEP_SECONDS), "--scrape-interval", str(SCRAPE_SECONDS),
            "--lookback", str(LOOKBACK_SECONDS), "--output-dir", str(run_dir / "prometheus_raw"),
        ]
        result = subprocess.run(
            collector_command, cwd=ROOT, text=True, capture_output=True,
            timeout=180, check=False,
        )
        with (run_dir / "collector_stdout.log").open("x", encoding="utf-8") as stream:
            stream.write(result.stdout)
        with (run_dir / "collector_stderr.log").open("x", encoding="utf-8") as stream:
            stream.write(result.stderr)
        finished_epoch = epoch_now()
        record_boundary(metadata["boundaries"], "collector_finished", finished_epoch)
        metadata["collector_exit_code"] = result.returncode
        metadata["status"] = "completed" if exit_code == 0 and result.returncode == 0 else "partial"
        metadata["events"].append({"event": "collector_finished", "observed_at_utc": utc_at(finished_epoch)})
        atomic_json(metadata_path, metadata)
        return 0 if metadata["status"] == "completed" else 1
    except Exception as exc:
        persist_failure(metadata, metadata_path, exc)
        print(f"Experiment failed: {exc}", file=sys.stderr)
        return 1


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        config = validate_config(args)
    except ValueError as exc:
        parser.error(str(exc))
    return run_experiment(
        config,
        namespace=args.namespace,
        container=args.container,
        pod_selector=args.pod_selector,
        target_path=args.target_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
