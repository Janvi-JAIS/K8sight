# CFS Quota Throttling and CPU Censoring Analysis

## Overview
This analysis computes actual Linux Completely Fair Scheduler (CFS) quota throttling telemetry
and evaluates CPU demand censoring across recorded workload benchmark runs.

## Summary of Findings
- **Total runs analyzed**: 60
- **Valid PHP-Apache runs with CFS telemetry**: 55
- **CFS Throttled Period Ratio (PHP-Apache)**:
  - **Min**: 54.95%
  - **Max**: 96.54%
  - **Mean**: 83.24%
  - **Median**: 84.06%
- **Censoring Prevalence**: 55 / 55 runs (100.0%) exhibit severe CPU demand censoring.

## Core Scientific Conclusion
Because the PHP-Apache reference workload experienced 55% to 96% throttled periods under load,
observed CPU usage near 500m represents an artificial ceiling imposed by the Linux kernel CFS quota,
NOT unconstrained application demand.

Consequently:
1. Historical and live CPU usage percentiles are strictly **LOWER BOUNDS** on true demand.
2. The legacy proxy `cpu_usage > static_limit` was structurally invalid because CFS prevents usage from exceeding the limit.
3. K8sight's recommendation engine now explicitly flags CPU estimates as `LOWER_BOUND` when throttling is detected.
