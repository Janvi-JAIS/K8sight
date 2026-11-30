"""
K8sight Reference Workload Registry and Validation Helper

Defines the immutable reference workload identity and validation status helper.
Strictly decoupled from environment variables, configuration files, and runtime settings.
"""

from typing import Optional, Tuple, Dict, Any

# Canonical immutable reference workload identity.
# Only workloads with multi-run benchmark datasets, cross-validated models,
# and verified right-sizing policies belong in this registry.
VALIDATED_REFERENCE_WORKLOADS: frozenset[Tuple[str, str, str]] = frozenset({
    ("default", "php-apache", "hpa-example"),
})

REFERENCE_ADVISORY_NOTICE: Dict[str, Any] = {
    "level": "info",
    "generalization_validated": True,
    "message": (
        "Reference benchmark workload: Model accuracy, forecasting, and right-sizing "
        "verified on multi-run benchmark datasets."
    ),
}

UNVALIDATED_ADVISORY_NOTICE: Dict[str, Any] = {
    "level": "warning",
    "generalization_validated": False,
    "message": (
        "Cross-Workload ML Advisory: The active Random Forest V2 model was trained on "
        "HTTP microbenchmark patterns (php-apache). While time-series feature extraction "
        "and 60s CPU forecasting execute deterministically, classification accuracy on "
        "this workload type has not been empirically validated. Resource recommendations "
        "are governed by conservative safety gates and observation percentiles."
    ),
}


def is_workload_reference_validated(
    namespace: Optional[str],
    deployment: Optional[str],
    container: Optional[str],
) -> bool:
    """
    Determines whether a given (namespace, deployment, container) exact 3-tuple
    matches an explicitly validated reference workload.

    Guarantees:
    - Pure in-memory membership check against an immutable frozenset.
    - Zero dependency on os.environ, config overrides, or command-line arguments.
    - Requires exact, case-sensitive string matching with whitespace stripping.
    - Evaluates to False if any parameter is None or empty.
    """
    if not namespace or not deployment or not container:
        return False

    key = (str(namespace).strip(), str(deployment).strip(), str(container).strip())
    return key in VALIDATED_REFERENCE_WORKLOADS


def get_workload_validation_status(
    namespace: Optional[str],
    deployment: Optional[str],
    container: Optional[str],
) -> Tuple[str, Dict[str, Any]]:
    """
    Returns the canonical validation status string and advisory notice dictionary.

    Returns
    -------
    Tuple[str, Dict[str, Any]]
        - Status string: 'reference_benchmark_validated' or 'unvalidated_workload_type'
        - Advisory dictionary with 'level', 'generalization_validated', and 'message'
    """
    is_ref = is_workload_reference_validated(namespace, deployment, container)
    status = "reference_benchmark_validated" if is_ref else "unvalidated_workload_type"
    notice = dict(REFERENCE_ADVISORY_NOTICE if is_ref else UNVALIDATED_ADVISORY_NOTICE)
    return status, notice
