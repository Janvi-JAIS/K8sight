"""
Regression tests for Phase 1: Immutable Reference Workload Validation Registry.

Verifies:
1. Canonical PHP-Apache returns validated.
2. Node.js remains unvalidated.
3. Environment-variable overrides cannot validate Node.js.
4. Wrong namespace, deployment or container returns unvalidated.
5. Both pipelines return consistent validation status.
"""

import os
import sys
import pytest
from pathlib import Path

# Add ui/backend to sys.path so backend modules are directly importable
BACKEND_DIR = Path(__file__).resolve().parent / "ui" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from reference_registry import (
    VALIDATED_REFERENCE_WORKLOADS,
    REFERENCE_ADVISORY_NOTICE,
    UNVALIDATED_ADVISORY_NOTICE,
    is_workload_reference_validated,
    get_workload_validation_status,
)


def test_1_canonical_php_apache_validated():
    """Canonical PHP-Apache (default, php-apache, hpa-example) must return validated."""
    is_valid = is_workload_reference_validated("default", "php-apache", "hpa-example")
    assert is_valid is True, "Canonical PHP-Apache must be validated"

    status, notice = get_workload_validation_status("default", "php-apache", "hpa-example")
    assert status == "reference_benchmark_validated"
    assert notice["level"] == "info"
    assert notice["generalization_validated"] is True
    assert "Reference benchmark workload" in notice["message"]


def test_2_nodejs_remains_unvalidated():
    """Node.js (validation, node-app, node-server) must remain unvalidated."""
    is_valid = is_workload_reference_validated("validation", "node-app", "node-server")
    assert is_valid is False, "Node.js must not be reference-validated"

    status, notice = get_workload_validation_status("validation", "node-app", "node-server")
    assert status == "unvalidated_workload_type"
    assert notice["level"] == "warning"
    assert notice["generalization_validated"] is False
    assert "Cross-Workload ML Advisory" in notice["message"]


def test_3_env_variable_overrides_cannot_validate_nodejs(monkeypatch):
    """
    Attempt to spoof reference validation by overriding environment variables
    and config properties to point to Node.js.
    Validation must remain strictly False.
    """
    monkeypatch.setenv("TARGET_WORKLOAD", "node-app")
    monkeypatch.setenv("TARGET_NAMESPACE", "validation")
    monkeypatch.setenv("TARGET_CONTAINER", "node-server")

    # Mutate config attributes to simulate runtime reconfiguration
    monkeypatch.setattr(config, "TARGET_WORKLOAD", "node-app")
    monkeypatch.setattr(config, "TARGET_NAMESPACE", "validation")
    monkeypatch.setattr(config, "TARGET_CONTAINER", "node-server")

    # Even with config pointing directly to node-app, registry check must reject it
    is_valid = is_workload_reference_validated("validation", "node-app", "node-server")
    assert is_valid is False, "Environment variable overrides MUST NOT validate Node.js"

    status, notice = get_workload_validation_status("validation", "node-app", "node-server")
    assert status == "unvalidated_workload_type"
    assert notice["generalization_validated"] is False


def test_4_wrong_namespace_deployment_or_container():
    """Any deviation in namespace, deployment, or container must return unvalidated."""
    # Wrong namespace
    assert is_workload_reference_validated("prod", "php-apache", "hpa-example") is False
    assert is_workload_reference_validated("validation", "php-apache", "hpa-example") is False

    # Wrong deployment
    assert is_workload_reference_validated("default", "php-worker", "hpa-example") is False
    assert is_workload_reference_validated("default", "node-app", "hpa-example") is False

    # Wrong container (e.g. sidecar in canonical pod)
    assert is_workload_reference_validated("default", "php-apache", "istio-proxy") is False
    assert is_workload_reference_validated("default", "php-apache", "envoy") is False
    assert is_workload_reference_validated("default", "php-apache", "default") is False

    # None or empty parameters
    assert is_workload_reference_validated(None, "php-apache", "hpa-example") is False
    assert is_workload_reference_validated("default", None, "hpa-example") is False
    assert is_workload_reference_validated("default", "php-apache", None) is False
    assert is_workload_reference_validated("", "", "") is False


def test_5_both_pipelines_consistent_validation_status():
    """
    Verify that live_pipeline and comparison_pipeline resolve identical
    validation_status and advisory_notice for both canonical PHP and Node.js.
    """
    from live_pipeline import get_workload_validation_status as live_get_status
    from comparison_pipeline import get_workload_validation_status as comp_get_status

    # Check that both pipelines import the identical helper function
    assert live_get_status is get_workload_validation_status
    assert comp_get_status is get_workload_validation_status

    # 1. Canonical PHP
    php_status_live, php_notice_live = live_get_status("default", "php-apache", "hpa-example")
    php_status_comp, php_notice_comp = comp_get_status("default", "php-apache", "hpa-example")
    assert php_status_live == "reference_benchmark_validated"
    assert php_status_comp == "reference_benchmark_validated"
    assert php_notice_live == php_notice_comp
    assert php_notice_live["level"] == "info"

    # 2. Node.js
    node_status_live, node_notice_live = live_get_status("validation", "node-app", "node-server")
    node_status_comp, node_notice_comp = comp_get_status("validation", "node-app", "node-server")
    assert node_status_live == "unvalidated_workload_type"
    assert node_status_comp == "unvalidated_workload_type"
    assert node_notice_live == node_notice_comp
    assert node_notice_live["level"] == "warning"

    # 3. Arbitrary workload
    arb_status_live, arb_notice_live = live_get_status("kube-system", "coredns", "coredns")
    arb_status_comp, arb_notice_comp = comp_get_status("kube-system", "coredns", "coredns")
    assert arb_status_live == "unvalidated_workload_type"
    assert arb_status_comp == "unvalidated_workload_type"
    assert arb_notice_live == arb_notice_comp
