"""Focused offline unit tests for Phase 2.6 Step 4B: Minimal Locust Parameterization.

Verifies the 10 core requirements:
1. Default request path is '/'.
2. Configured request path '/cpu-work?duration=0.2' is read correctly.
3. Malformed request path (e.g. whitespace) raises ValueError.
4. Default launcher identity resolves to default/php-apache/hpa-example.
5. Node.js configuration resolves to validation/node-app/node-server.
6. Pod discovery and Prometheus selectors format strings using configured namespace/selector/container.
7. PHP-Apache 300m headroom requirement on >=300m limit preserved (e.g. 500m limit requires 300m).
8. 200m CPU limit requires 100m headroom (50%).
9. Insufficient headroom rejected (e.g. 150m usage against 200m limit).
10. Non-positive (<= 0) or non-numeric/nan limits rejected.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

from experiment_kit.generators.config import WorkloadConfig
from experiment_kit.generators.locustfile import get_target_path
from experiment_kit.generators.shapes import get_shape_instance
from experiment_kit.launcher import (
    DEFAULT_CONTAINER,
    DEFAULT_NAMESPACE,
    DEFAULT_POD_SELECTOR,
    DEFAULT_TARGET_PATH,
    TARGET_URL,
    build_parser,
    calculate_required_headroom,
    command_environment,
    enforce_cpu_headroom,
    kubectl_target,
    observe_cpu,
    run_experiment,
    validate_config,
    validate_target_path,
)


class TestLocustParameterization(unittest.TestCase):
    """Test suite covering the 10 Step 4B parameterization requirements."""

    # 1. Default request path is '/'
    def test_01_default_request_path_is_root(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_target_path(), "/")
        self.assertEqual(DEFAULT_TARGET_PATH, "/")
        self.assertEqual(validate_target_path(None), "/")
        self.assertEqual(validate_target_path(""), "/")
        self.assertEqual(validate_target_path("   "), "/")
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "test-001", "--pattern", "stable", "--load-level", "low",
            "--replicate", "1", "--seed", "42", "--duration", "60",
        ])
        self.assertEqual(args.target_path, "/")

    # 2. Configured request path '/cpu-work?duration=0.2' is read correctly
    def test_02_configured_request_path_is_read_correctly(self):
        target_path = "/cpu-work?duration=0.2"
        with patch.dict(os.environ, {"K8SIGHT_TARGET_PATH": target_path}):
            self.assertEqual(get_target_path(), target_path)
        self.assertEqual(validate_target_path(target_path), target_path)
        # Without leading slash it should automatically prepend '/'
        self.assertEqual(validate_target_path("cpu-work?duration=0.2"), target_path)

        config = WorkloadConfig(
            run_id="test-node-001", pattern="stable", load_level="low",
            replicate=1, random_seed=42, duration_seconds=60,
            target_host=TARGET_URL,
        )
        env = command_environment(config, target_path=target_path)
        self.assertEqual(env["K8SIGHT_TARGET_PATH"], target_path)

    # 3. Malformed request path (e.g. whitespace) raises ValueError
    def test_03_malformed_request_path_raises_value_error(self):
        for bad_path in ("/cpu work", "/path with space", "path\twith\ttab", "path\nnewline"):
            with patch.dict(os.environ, {"K8SIGHT_TARGET_PATH": bad_path}):
                with self.assertRaises(ValueError):
                    get_target_path()
            with self.assertRaises(ValueError):
                validate_target_path(bad_path)

    # 4. Default launcher identity resolves to default/php-apache/hpa-example
    def test_04_default_launcher_identity_resolves_to_php_apache(self):
        self.assertEqual(DEFAULT_NAMESPACE, "default")
        self.assertEqual(DEFAULT_POD_SELECTOR, "app=php-apache")
        self.assertEqual(DEFAULT_CONTAINER, "hpa-example")

        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "test-001", "--pattern", "stable", "--load-level", "low",
            "--replicate", "1", "--seed", "42", "--duration", "60",
        ])
        self.assertEqual(args.namespace, "default")
        self.assertEqual(args.pod_selector, "app=php-apache")
        self.assertEqual(args.container, "hpa-example")
        self.assertEqual(args.target_path, "/")

    # 5. Node.js configuration resolves to validation/node-app/node-server
    def test_05_nodejs_configuration_resolves_correctly(self):
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "test-node-001", "--pattern", "stable", "--load-level", "low",
            "--replicate", "1", "--seed", "42", "--duration", "60",
            "--namespace", "validation",
            "--container", "node-server",
            "--pod-selector", "app=node-app",
            "--target-path", "/cpu-work?duration=0.2",
        ])
        self.assertEqual(args.namespace, "validation")
        self.assertEqual(args.container, "node-server")
        self.assertEqual(args.pod_selector, "app=node-app")
        self.assertEqual(args.target_path, "/cpu-work?duration=0.2")

    # 6. Pod discovery and Prometheus selectors format strings using configured namespace/selector/container
    def test_06_selectors_format_strings_with_configured_identity(self):
        fake_pod_json = json.dumps({
            "items": [{
                "metadata": {"name": "node-app-6c9b5d4967-abcde", "uid": "uid-node-123"},
                "status": {
                    "phase": "Running",
                    "containerStatuses": [{
                        "name": "node-server",
                        "ready": True,
                        "restartCount": 0,
                        "containerID": "containerd://node-server-cid",
                    }],
                },
                "spec": {
                    "nodeName": "desktop-control-plane",
                    "containers": [{
                        "name": "node-server",
                        "image": "node:24-alpine",
                        "resources": {"limits": {"cpu": "200m", "memory": "256Mi"}},
                    }],
                },
            }]
        })
        with patch("experiment_kit.launcher.run_command", return_value=fake_pod_json) as mock_run:
            target = kubectl_target(
                namespace="validation",
                selector="app=node-app",
                container="node-server",
            )
            mock_run.assert_called_once_with([
                "kubectl", "get", "pods", "-n", "validation", "-l", "app=node-app", "-o", "json",
            ])
            self.assertEqual(target["name"], "node-app-6c9b5d4967-abcde")
            self.assertEqual(target["namespace"], "validation")
            self.assertEqual(target["container"], "node-server")

        # Test Prometheus selector query formatting
        recorded_urls = []
        def fake_urlopen(req, timeout=5):
            url = req if isinstance(req, str) else req.get_full_url()
            recorded_urls.append(url)
            mock_resp = MagicMock()
            if "/api/v1/query?" in url:
                doc = {
                    "status": "success",
                    "data": {"result": [{
                        "metric": {
                            "namespace": "validation",
                            "pod": "node-app-6c9b5d4967-abcde",
                            "container": "node-server",
                            "name": "node-server-cid",
                        },
                        "value": [1005, "0.05"],
                    }]},
                }
            else:
                doc = {
                    "status": "success",
                    "data": {"resultType": "matrix", "result": [{
                        "metric": {
                            "namespace": "validation",
                            "pod": "node-app-6c9b5d4967-abcde",
                            "container": "node-server",
                            "name": "node-server-cid",
                        },
                        "values": [[1000, "1000"], [1005, "1004"]],
                    }]},
                }
            mock_resp.read.return_value = json.dumps(doc).encode("utf-8")
            mock_resp.__enter__.return_value = mock_resp
            return mock_resp

        with (
            patch("experiment_kit.launcher.epoch_now", return_value=1005),
            patch("experiment_kit.launcher.urlopen", side_effect=fake_urlopen),
        ):
            obs = observe_cpu(
                pod_name="node-app-6c9b5d4967-abcde",
                container_id="containerd://node-server-cid",
                pod_uid="uid-node-123",
                namespace="validation",
                container="node-server",
            )
            self.assertAlmostEqual(obs["cpu_cores"], 0.05)
            # Verify the URLs contained the specific namespace and container
            unquoted_queries = [unquote(u) for u in recorded_urls]
            expected_selector = 'container_cpu_usage_seconds_total{namespace="validation",pod="node-app-6c9b5d4967-abcde",container="node-server"}'
            for u in unquoted_queries:
                self.assertIn(expected_selector, u)

    # 7. PHP-Apache 300m headroom requirement on >=300m limit preserved
    def test_07_php_apache_300m_headroom_preserved(self):
        self.assertEqual(calculate_required_headroom(500.0), 300.0)
        self.assertEqual(calculate_required_headroom(300.0), 300.0)
        self.assertEqual(calculate_required_headroom(1000.0), 300.0)

        # 500m limit with 200m usage (0.200 cores) gives 300m headroom: PASS
        self.assertEqual(enforce_cpu_headroom(0.200, "500m"), 500.0)
        # 500m limit with 201m usage (0.201 cores) gives 299m headroom (< 300m): FAIL
        with self.assertRaisesRegex(RuntimeError, "at least 300m headroom is required"):
            enforce_cpu_headroom(0.201, "500m")

    # 8. 200m CPU limit requires 100m headroom (50%)
    def test_08_200m_limit_requires_100m_headroom(self):
        self.assertEqual(calculate_required_headroom(200.0), 100.0)
        # 50m usage against 200m limit -> 150m headroom >= 100m: PASS
        self.assertEqual(enforce_cpu_headroom(0.050, "200m"), 200.0)
        # 100m usage against 200m limit -> 100m headroom >= 100m: PASS
        self.assertEqual(enforce_cpu_headroom(0.100, "200m"), 200.0)

    # 9. Insufficient headroom rejected (e.g. 150m usage against 200m limit)
    def test_09_insufficient_headroom_rejected(self):
        # 150m usage against 200m limit -> 50m headroom < 100m: FAIL
        with self.assertRaisesRegex(RuntimeError, "at least 100.0m \\(50% of limit\\) headroom is required"):
            enforce_cpu_headroom(0.150, "200m")
        # 101m usage against 200m limit -> 99m headroom < 100m: FAIL
        with self.assertRaisesRegex(RuntimeError, "at least 100.0m \\(50% of limit\\) headroom is required"):
            enforce_cpu_headroom(0.101, "200m")

    # 10. Non-positive (<= 0) or non-numeric/nan limits rejected
    def test_10_non_positive_and_invalid_limits_rejected(self):
        for invalid_limit_m in (0.0, -100.0, float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(RuntimeError):
                calculate_required_headroom(invalid_limit_m)

        for invalid_limit in ("0m", "-100m", "nan", "inf", "-inf", "abc", ""):
            with self.assertRaises(RuntimeError):
                enforce_cpu_headroom(0.0, invalid_limit)

        for invalid_cpu in (float("nan"), float("inf"), float("-inf"), -0.05):
            with self.assertRaises(RuntimeError):
                enforce_cpu_headroom(invalid_cpu, "200m")


class TestSpikeParameterization(unittest.TestCase):
    """Focused offline unit tests for minimal spike parameterization support."""

    def test_canonical_spike_default_is_15_users(self):
        """Verify canonical Spike-Low without override defaults to 15 users, 2 baseline."""
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "spike-canonical-001",
            "--pattern", "spike",
            "--load-level", "low",
            "--replicate", "1",
            "--seed", "42",
            "--duration", "120",
        ])
        self.assertIsNone(args.custom_spike_users)
        config = validate_config(args)
        self.assertEqual(config.custom_params, {})

        params = config.get_resolved_parameters()
        self.assertEqual(params["baseline_users"], 2)
        self.assertEqual(params["spike_users"], 15)
        self.assertEqual(params["stages"], [
            (0, 39, 2),
            (39, 79, 15),
            (79, 120, 2),
        ])

        shape = get_shape_instance(config)
        self.assertEqual(shape.get_target_users_at_time(0.0), 2)
        self.assertEqual(shape.get_target_users_at_time(20.0), 2)
        self.assertEqual(shape.get_target_users_at_time(38.9), 2)
        self.assertEqual(shape.get_target_users_at_time(39.0), 15)
        self.assertEqual(shape.get_target_users_at_time(50.0), 15)
        self.assertEqual(shape.get_target_users_at_time(78.9), 15)
        self.assertEqual(shape.get_target_users_at_time(79.0), 2)
        self.assertEqual(shape.get_target_users_at_time(100.0), 2)
        self.assertEqual(shape.get_target_users_at_time(120.0), 2)
        self.assertIsNone(shape.get_target_users_at_time(120.1))

    def test_custom_spike_users_override_to_8(self):
        """Verify --custom-spike-users 8 overrides only spike concurrency to 8 users."""
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "node-spike-safety8u-r1-20261115",
            "--pattern", "spike",
            "--load-level", "low",
            "--replicate", "1",
            "--seed", "2026111501",
            "--duration", "120",
            "--custom-spike-users", "8",
            "--namespace", "validation",
            "--container", "node-server",
            "--pod-selector", "app=node-app",
            "--target-path", "/cpu-work?duration=0.05",
        ])
        self.assertEqual(args.custom_spike_users, 8)
        config = validate_config(args)
        self.assertEqual(config.custom_params, {"spike_users": 8})

        params = config.get_resolved_parameters()
        self.assertEqual(params["baseline_users"], 2)
        self.assertEqual(params["spike_users"], 8)
        self.assertEqual(params["stages"], [
            (0, 39, 2),
            (39, 79, 8),
            (79, 120, 2),
        ])

        shape = get_shape_instance(config)
        # Stage 1: 39s baseline (0 to 39) -> 2 users
        self.assertEqual(shape.get_target_users_at_time(0.0), 2)
        self.assertEqual(shape.get_target_users_at_time(20.0), 2)
        self.assertEqual(shape.get_target_users_at_time(38.9), 2)
        # Stage 2: 40s pulse (39 to 79) -> 8 users
        self.assertEqual(shape.get_target_users_at_time(39.0), 8)
        self.assertEqual(shape.get_target_users_at_time(59.0), 8)
        self.assertEqual(shape.get_target_users_at_time(78.9), 8)
        # Stage 3: 41s recovery (79 to 120) -> 2 users
        self.assertEqual(shape.get_target_users_at_time(79.0), 2)
        self.assertEqual(shape.get_target_users_at_time(100.0), 2)
        self.assertEqual(shape.get_target_users_at_time(120.0), 2)
        self.assertIsNone(shape.get_target_users_at_time(120.5))

    def test_custom_spike_users_validation_rejections(self):
        """Verify invalid custom-spike-users configurations are rejected."""
        parser = build_parser()

        # Rejected when pattern is not spike
        args_stable = parser.parse_args([
            "--run-id", "test-reject-001",
            "--pattern", "stable",
            "--load-level", "low",
            "--replicate", "1",
            "--seed", "42",
            "--duration", "120",
            "--custom-spike-users", "8",
        ])
        with self.assertRaisesRegex(ValueError, "only supported when --pattern is 'spike'"):
            validate_config(args_stable)

        # Rejected when custom-spike-users <= 0
        for bad_users in ("0", "-5"):
            args_nonpos = parser.parse_args([
                "--run-id", "test-reject-002",
                "--pattern", "spike",
                "--load-level", "low",
                "--replicate", "1",
                "--seed", "42",
                "--duration", "120",
                "--custom-spike-users", bad_users,
            ])
            with self.assertRaisesRegex(ValueError, "must be a positive integer"):
                validate_config(args_nonpos)

        # Direct WorkloadConfig validation rejects invalid spike_users
        cfg_bad_pattern = WorkloadConfig(
            run_id="test-reject-003", pattern="periodic", load_level="low",
            custom_params={"spike_users": 8},
        )
        with self.assertRaisesRegex(ValueError, "only valid for 'spike' pattern"):
            cfg_bad_pattern.validate()

        cfg_bad_val = WorkloadConfig(
            run_id="test-reject-004", pattern="spike", load_level="low",
            custom_params={"spike_users": -2},
        )
        with self.assertRaisesRegex(ValueError, "must be a positive integer"):
            cfg_bad_val.validate()

    def test_environment_isolation_and_propagation(self):
        """Verify environment isolation and propagation of custom parameters."""
        # 1. When custom_params is empty, outer K8SIGHT_CUSTOM_PARAMS is stripped and not set
        cfg_default = WorkloadConfig(
            run_id="test-env-001", pattern="spike", load_level="low",
            duration_seconds=120, target_host=TARGET_URL,
        )
        env_clean = command_environment(cfg_default, base={"K8SIGHT_CUSTOM_PARAMS": '{"spike_users": 99}'})
        self.assertNotIn("K8SIGHT_CUSTOM_PARAMS", env_clean)

        # 2. When custom_params is provided, it is serialized into K8SIGHT_CUSTOM_PARAMS
        cfg_custom = WorkloadConfig(
            run_id="test-env-002", pattern="spike", load_level="low",
            duration_seconds=120, target_host=TARGET_URL,
            custom_params={"spike_users": 8},
        )
        env_with_custom = command_environment(cfg_custom)
        self.assertIn("K8SIGHT_CUSTOM_PARAMS", env_with_custom)
        self.assertEqual(json.loads(env_with_custom["K8SIGHT_CUSTOM_PARAMS"]), {"spike_users": 8})

        # 3. Simulate subprocess WorkloadConfig.from_env() reading K8SIGHT_CUSTOM_PARAMS
        with patch.dict(os.environ, {
            "K8SIGHT_RUN_ID": "test-env-003",
            "K8SIGHT_PATTERN": "spike",
            "K8SIGHT_LOAD_LEVEL": "low",
            "K8SIGHT_DURATION": "120",
            "K8SIGHT_CUSTOM_PARAMS": json.dumps({"spike_users": 8}),
        }):
            loaded_cfg = WorkloadConfig.from_env()
            self.assertEqual(loaded_cfg.custom_params, {"spike_users": 8})
            loaded_params = loaded_cfg.get_resolved_parameters()
            self.assertEqual(loaded_params["spike_users"], 8)
            self.assertEqual(loaded_params["baseline_users"], 2)

    def test_metadata_records_safety_spike_attributes(self):
        """Verify experiment_metadata.json records spike_users, training_eligible=False, and safety note."""
        with tempfile.TemporaryDirectory() as temp:
            runs_dir = Path(temp) / "run_records"
            runs_dir.mkdir()

            config = WorkloadConfig(
                run_id="node-spike-safety8u-r1-20261115",
                pattern="spike",
                load_level="low",
                replicate=1,
                random_seed=2026111501,
                duration_seconds=120,
                target_host=TARGET_URL,
                custom_params={"spike_users": 8},
            )

            target = {
                "name": "node-app-fake",
                "uid": "uid-node-fake",
                "container_id": "containerd://node-fake-cid",
                "ready": True,
                "resources": {"limits": {"cpu": "200m"}},
            }
            cpu_result = {
                "cpu_cores": 0.005,
                "source_sample_epoch": 1000,
                "source_sample_utc": "2026-11-15T00:00:00Z",
                "source_sample_age_seconds": 2,
                "freshness_checked_at_epoch": 1002,
                "freshness_checked_at_utc": "2026-11-15T00:00:02Z",
                "freshness_range_start_epoch": 972,
                "freshness_range_end_epoch": 1002,
                "freshness_step_seconds": 5,
                "series_labels": {},
            }

            with (
                patch("experiment_kit.launcher.PYTHON", Path(sys.executable)),
                patch("experiment_kit.launcher.kubectl_target", return_value=target),
                patch("experiment_kit.launcher.observe_cpu", return_value=cpu_result),
                patch("experiment_kit.launcher.time.sleep"),
                patch("experiment_kit.launcher.run_locust", return_value=0),
                patch("experiment_kit.launcher.subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")),
            ):
                result = run_experiment(
                    config,
                    runs_dir=runs_dir,
                    baseline_seconds=1,
                    cooldown_seconds=1,
                    namespace="validation",
                    container="node-server",
                    pod_selector="app=node-app",
                    target_path="/cpu-work?duration=0.05",
                )

            self.assertEqual(result, 0)
            meta_path = runs_dir / config.run_id / "experiment_metadata.json"
            self.assertTrue(meta_path.exists())
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

            self.assertEqual(metadata["run_id"], "node-spike-safety8u-r1-20261115")
            self.assertEqual(metadata["pattern"], "spike")
            self.assertEqual(metadata["load_level"], "low")
            self.assertEqual(metadata["spike_users"], 8)
            self.assertFalse(metadata["training_eligible"])
            self.assertEqual(metadata["custom_params"], {"spike_users": 8})
            self.assertEqual(metadata["note"], "Preliminary safety experiment, not the canonical benchmark.")

    def test_canonical_run_metadata_omits_safety_overrides(self):
        """Verify canonical Spike-Low experiment_metadata.json does not contain custom safety notes."""
        with tempfile.TemporaryDirectory() as temp:
            runs_dir = Path(temp) / "run_records"
            runs_dir.mkdir()

            config = WorkloadConfig(
                run_id="spike-canonical-r1",
                pattern="spike",
                load_level="low",
                replicate=1,
                random_seed=42,
                duration_seconds=120,
                target_host=TARGET_URL,
            )

            target = {
                "name": "php-apache-fake",
                "uid": "uid-php-fake",
                "container_id": "containerd://php-fake-cid",
                "ready": True,
                "resources": {"limits": {"cpu": "500m"}},
            }
            cpu_result = {
                "cpu_cores": 0.010,
                "source_sample_epoch": 1000,
                "source_sample_utc": "2026-11-15T00:00:00Z",
                "source_sample_age_seconds": 2,
                "freshness_checked_at_epoch": 1002,
                "freshness_checked_at_utc": "2026-11-15T00:00:02Z",
                "freshness_range_start_epoch": 972,
                "freshness_range_end_epoch": 1002,
                "freshness_step_seconds": 5,
                "series_labels": {},
            }

            with (
                patch("experiment_kit.launcher.PYTHON", Path(sys.executable)),
                patch("experiment_kit.launcher.kubectl_target", return_value=target),
                patch("experiment_kit.launcher.observe_cpu", return_value=cpu_result),
                patch("experiment_kit.launcher.time.sleep"),
                patch("experiment_kit.launcher.run_locust", return_value=0),
                patch("experiment_kit.launcher.subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")),
            ):
                result = run_experiment(
                    config,
                    runs_dir=runs_dir,
                    baseline_seconds=1,
                    cooldown_seconds=1,
                )

            self.assertEqual(result, 0)
            meta_path = runs_dir / config.run_id / "experiment_metadata.json"
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

            self.assertEqual(metadata["run_id"], "spike-canonical-r1")
            self.assertNotIn("spike_users", metadata)
            self.assertNotIn("custom_params", metadata)
            self.assertNotIn("note", metadata)
            self.assertFalse(metadata["training_eligible"])


class TestRandomSpikeParameterization(unittest.TestCase):
    """Focused offline unit tests for minimal random-spike parameterization support."""

    def test_canonical_random_spike_default_is_8_to_16(self):
        """Verify canonical Random-Spike-Low without override defaults to range (8, 16) and 2 baseline."""
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "random-spike-canonical-001",
            "--pattern", "random_spike",
            "--load-level", "low",
            "--replicate", "1",
            "--seed", "42",
            "--duration", "120",
        ])
        self.assertIsNone(args.custom_random_spike_max)
        config = validate_config(args)
        self.assertEqual(config.custom_params, {})

        params = config.get_resolved_parameters()
        self.assertEqual(params["baseline_users"], 2)
        self.assertEqual(params["spike_user_range"], (8, 16))
        self.assertEqual(params["check_interval"], 15)
        self.assertEqual(params["spike_chance"], 0.20)
        self.assertEqual(params["spawn_rate"], 15)

    def test_custom_random_spike_max_8_resolves_to_4_to_8(self):
        """Verify --custom-random-spike-max 8 sets range to (4, 8) while preserving baseline and timing."""
        parser = build_parser()
        args = parser.parse_args([
            "--run-id", "node-random-spike-safety8u-r1-20261115",
            "--pattern", "random_spike",
            "--load-level", "low",
            "--replicate", "1",
            "--seed", "2026111501",
            "--duration", "120",
            "--custom-random-spike-max", "8",
            "--namespace", "validation",
            "--container", "node-server",
            "--pod-selector", "app=node-app",
            "--target-path", "/cpu-work?duration=0.05",
        ])
        self.assertEqual(args.custom_random_spike_max, 8)
        config = validate_config(args)
        self.assertEqual(config.custom_params, {"spike_user_range": [4, 8]})

        params = config.get_resolved_parameters()
        self.assertEqual(params["baseline_users"], 2)
        self.assertEqual(params["spike_user_range"], (4, 8))
        self.assertEqual(params["check_interval"], 15)
        self.assertEqual(params["spike_chance"], 0.20)
        self.assertEqual(params["spawn_rate"], 15)

        # Verify shape user values are strictly within {2} U [4, 8]
        shape = get_shape_instance(config)
        sampled_users = set()
        for t in range(0, 120, 5):
            u = shape.get_target_users_at_time(float(t))
            sampled_users.add(u)
        for u in sampled_users:
            self.assertTrue(u == 2 or (4 <= u <= 8), f"Sampled user count {u} outside expected bounds")

    def test_custom_random_spike_validation_rejections(self):
        """Verify invalid custom-random-spike-max values and cross-pattern usage are rejected."""
        parser = build_parser()

        # Rejected when pattern is not random_spike
        for non_random in ("spike", "stable", "periodic", "increasing"):
            args_bad_pattern = parser.parse_args([
                "--run-id", "test-reject-rs-001",
                "--pattern", non_random,
                "--load-level", "low",
                "--replicate", "1",
                "--seed", "42",
                "--duration", "120",
                "--custom-random-spike-max", "8",
            ])
            with self.assertRaisesRegex(ValueError, "only supported when --pattern is 'random_spike'"):
                validate_config(args_bad_pattern)

        # Rejected when max <= 0
        for bad_max in ("0", "-1", "-10"):
            args_nonpos = parser.parse_args([
                "--run-id", "test-reject-rs-002",
                "--pattern", "random_spike",
                "--load-level", "low",
                "--replicate", "1",
                "--seed", "42",
                "--duration", "120",
                "--custom-random-spike-max", bad_max,
            ])
            with self.assertRaisesRegex(ValueError, "must be a positive integer"):
                validate_config(args_nonpos)

        # Rejected when max < minimum (4)
        for below_min in ("1", "2", "3"):
            args_below = parser.parse_args([
                "--run-id", "test-reject-rs-003",
                "--pattern", "random_spike",
                "--load-level", "low",
                "--replicate", "1",
                "--seed", "42",
                "--duration", "120",
                "--custom-random-spike-max", below_min,
            ])
            with self.assertRaisesRegex(ValueError, "cannot be below the configured minimum"):
                validate_config(args_below)

        # Direct WorkloadConfig validation rejects invalid spike_user_range
        cfg_bad_pattern = WorkloadConfig(
            run_id="test-reject-rs-004", pattern="spike", load_level="low",
            custom_params={"spike_user_range": [4, 8]},
        )
        with self.assertRaisesRegex(ValueError, "only valid for 'random_spike' pattern"):
            cfg_bad_pattern.validate()

        cfg_bad_len = WorkloadConfig(
            run_id="test-reject-rs-005", pattern="random_spike", load_level="low",
            custom_params={"spike_user_range": [4]},
        )
        with self.assertRaisesRegex(ValueError, "must be a 2-element tuple or list"):
            cfg_bad_len.validate()

        cfg_inverted = WorkloadConfig(
            run_id="test-reject-rs-006", pattern="random_spike", load_level="low",
            custom_params={"spike_user_range": [10, 5]},
        )
        with self.assertRaisesRegex(ValueError, "cannot be below minimum"):
            cfg_inverted.validate()

    def test_deterministic_schedules_and_seed_variance(self):
        """Verify identical seed produces identical schedule, and different seeds can vary."""
        cfg_seed_a1 = WorkloadConfig(
            run_id="seed-a1", pattern="random_spike", load_level="low",
            duration_seconds=120, random_seed=2026111501,
            custom_params={"spike_user_range": [4, 8]},
        )
        cfg_seed_a2 = WorkloadConfig(
            run_id="seed-a2", pattern="random_spike", load_level="low",
            duration_seconds=120, random_seed=2026111501,
            custom_params={"spike_user_range": [4, 8]},
        )
        cfg_seed_b = WorkloadConfig(
            run_id="seed-b", pattern="random_spike", load_level="low",
            duration_seconds=120, random_seed=42,
            custom_params={"spike_user_range": [4, 8]},
        )

        shape_a1 = get_shape_instance(cfg_seed_a1)
        shape_a2 = get_shape_instance(cfg_seed_a2)
        shape_b = get_shape_instance(cfg_seed_b)

        schedule_a1 = [shape_a1.get_target_users_at_time(float(t)) for t in range(0, 120, 15)]
        schedule_a2 = [shape_a2.get_target_users_at_time(float(t)) for t in range(0, 120, 15)]
        schedule_b = [shape_b.get_target_users_at_time(float(t)) for t in range(0, 120, 15)]

        # Determinism: same seed produces identical schedule
        self.assertEqual(schedule_a1, schedule_a2)
        self.assertEqual(cfg_seed_a1.compute_schedule_hash(), cfg_seed_a2.compute_schedule_hash())

        # Seed variance: different seeds produce different schedules
        self.assertNotEqual(schedule_a1, schedule_b)
        self.assertNotEqual(cfg_seed_a1.compute_schedule_hash(), cfg_seed_b.compute_schedule_hash())

    def test_metadata_records_random_spike_safety_attributes(self):
        """Verify experiment_metadata.json records spike_user_range, training_eligible=False, and safety note."""
        with tempfile.TemporaryDirectory() as temp:
            runs_dir = Path(temp) / "run_records"
            runs_dir.mkdir()

            config = WorkloadConfig(
                run_id="node-random-spike-safety8u-r1-20261115",
                pattern="random_spike",
                load_level="low",
                replicate=1,
                random_seed=2026111501,
                duration_seconds=120,
                target_host=TARGET_URL,
                custom_params={"spike_user_range": [4, 8]},
            )

            target = {
                "name": "node-app-fake",
                "uid": "uid-node-fake",
                "container_id": "containerd://node-fake-cid",
                "ready": True,
                "resources": {"limits": {"cpu": "200m"}},
            }
            cpu_result = {
                "cpu_cores": 0.005,
                "source_sample_epoch": 1000,
                "source_sample_utc": "2026-11-15T00:00:00Z",
                "source_sample_age_seconds": 2,
                "freshness_checked_at_epoch": 1002,
                "freshness_checked_at_utc": "2026-11-15T00:00:02Z",
                "freshness_range_start_epoch": 972,
                "freshness_range_end_epoch": 1002,
                "freshness_step_seconds": 5,
                "series_labels": {},
            }

            with (
                patch("experiment_kit.launcher.PYTHON", Path(sys.executable)),
                patch("experiment_kit.launcher.kubectl_target", return_value=target),
                patch("experiment_kit.launcher.observe_cpu", return_value=cpu_result),
                patch("experiment_kit.launcher.time.sleep"),
                patch("experiment_kit.launcher.run_locust", return_value=0),
                patch("experiment_kit.launcher.subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")),
            ):
                result = run_experiment(
                    config,
                    runs_dir=runs_dir,
                    baseline_seconds=1,
                    cooldown_seconds=1,
                    namespace="validation",
                    container="node-server",
                    pod_selector="app=node-app",
                    target_path="/cpu-work?duration=0.05",
                )

            self.assertEqual(result, 0)
            meta_path = runs_dir / config.run_id / "experiment_metadata.json"
            self.assertTrue(meta_path.exists())
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

            self.assertEqual(metadata["run_id"], "node-random-spike-safety8u-r1-20261115")
            self.assertEqual(metadata["pattern"], "random_spike")
            self.assertEqual(metadata["load_level"], "low")
            self.assertEqual(metadata["spike_user_range"], [4, 8])
            self.assertFalse(metadata["training_eligible"])
            self.assertEqual(metadata["custom_params"], {"spike_user_range": [4, 8]})
            self.assertEqual(metadata["note"], "Preliminary safety experiment, not the canonical benchmark.")

    def test_canonical_random_spike_metadata_omits_safety_overrides(self):
        """Verify canonical Random-Spike experiment_metadata.json does not contain custom safety notes."""
        with tempfile.TemporaryDirectory() as temp:
            runs_dir = Path(temp) / "run_records"
            runs_dir.mkdir()

            config = WorkloadConfig(
                run_id="random-spike-canonical-r1",
                pattern="random_spike",
                load_level="low",
                replicate=1,
                random_seed=42,
                duration_seconds=120,
                target_host=TARGET_URL,
            )

            target = {
                "name": "php-apache-fake",
                "uid": "uid-php-fake",
                "container_id": "containerd://php-fake-cid",
                "ready": True,
                "resources": {"limits": {"cpu": "500m"}},
            }
            cpu_result = {
                "cpu_cores": 0.010,
                "source_sample_epoch": 1000,
                "source_sample_utc": "2026-11-15T00:00:00Z",
                "source_sample_age_seconds": 2,
                "freshness_checked_at_epoch": 1002,
                "freshness_checked_at_utc": "2026-11-15T00:00:02Z",
                "freshness_range_start_epoch": 972,
                "freshness_range_end_epoch": 1002,
                "freshness_step_seconds": 5,
                "series_labels": {},
            }

            with (
                patch("experiment_kit.launcher.PYTHON", Path(sys.executable)),
                patch("experiment_kit.launcher.kubectl_target", return_value=target),
                patch("experiment_kit.launcher.observe_cpu", return_value=cpu_result),
                patch("experiment_kit.launcher.time.sleep"),
                patch("experiment_kit.launcher.run_locust", return_value=0),
                patch("experiment_kit.launcher.subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")),
            ):
                result = run_experiment(
                    config,
                    runs_dir=runs_dir,
                    baseline_seconds=1,
                    cooldown_seconds=1,
                )

            self.assertEqual(result, 0)
            meta_path = runs_dir / config.run_id / "experiment_metadata.json"
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

            self.assertEqual(metadata["run_id"], "random-spike-canonical-r1")
            self.assertNotIn("spike_user_range", metadata)
            self.assertNotIn("custom_params", metadata)
            self.assertNotIn("note", metadata)
            self.assertFalse(metadata["training_eligible"])


if __name__ == "__main__":
    unittest.main()
