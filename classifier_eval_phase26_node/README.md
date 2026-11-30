# Phase 2.6 Zero-Shot Node.js Classifier Evaluation

## Overview
This directory contains the non-destructive, zero-shot evaluation of the frozen PHP-Apache-trained **K8sight Workload Classifier V2** against the canonical Phase 2.6 Node.js validation workload runs.

- **Model Evaluated**: `classifier_output_v2/workload_classifier.joblib` (`RandomForest_n400_d7_leaf1_all_16`)
- **Training Origin**: 255 windows across 27 Stage 1 PHP-Apache runs (`k8sight_cpu_memory_v2`, 500m CPU limit)
- **Target Workload**: `validation/node-app` (Node.js 24 Alpine, 200m CPU limit, single-threaded event loop)
- **Evaluated Runs (Canonical Only)**:
  - `node-stable-low-r1-2026111401` (1 window)
  - `node-increasing-low-r1-20261114` (2 windows)
  - `node-periodic-low-r1-20261115` (1 window)
- **Quarantined Exclusions**:
  - `node-spike-safety8u-r1-20261115` (Excluded — preliminary safety pulse, 8 users)
  - `node-random-spike-safety8u-r1-20261115` (Excluded — preliminary safety pulse, 4-8 users)

## Evaluation Results

### Sample Size & Statistical Significance Caveat
> [!IMPORTANT]
> Exactly **four active windows** are available across the three 120-second canonical validation traces (8-sample sliding window, 15-second cadence, stride 1). Results are strictly exploratory and illustrate domain shift dynamics rather than long-term generalization rates.

### Performance Summary
- **Total Evaluated Windows**: 4
- **Correct Predictions**: 1 / 4
- **Incorrect Predictions**: 3 / 4
- **Exploratory Accuracy**: 25.0% (0.2500)
- **Balanced Accuracy**: 33.33% (0.3333 across the 3 evaluated classes)

### Window-by-Window Predictions
| Window ID | Run ID | True Class | Predicted Class | Confidence | Correct? |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `node-stable-low-r1-2026111401_w1` | `node-stable-low-r1-2026111401` | `stable` | `increasing` | 92.05% | No |
| `node-increasing-low-r1-20261114_w1` | `node-increasing-low-r1-20261114` | `increasing` | `spike` | 50.11% | No |
| `node-increasing-low-r1-20261114_w2` | `node-increasing-low-r1-20261114` | `increasing` | `increasing` | 51.28% | **Yes** |
| `node-periodic-low-r1-20261115_w1` | `node-periodic-low-r1-20261115` | `periodic` | `increasing` | 58.72% | No |

### Confusion Matrix
| True \ Pred | stable | increasing | periodic | spike | random_spike | Total True |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `stable` | 0 | 1 | 0 | 0 | 0 | 1 |
| `increasing` | 0 | 1 | 0 | 1 | 0 | 2 |
| `periodic` | 0 | 1 | 0 | 0 | 0 | 1 |
| `spike` | 0 | 0 | 0 | 0 | 0 | 0 |
| `random_spike` | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total Pred** | **0** | **3** | **0** | **1** | **0** | **4** |

## Domain Shift & Architectural Root Causes
1. **Event Loop vs. Multi-Process Pre-Forking:**
   - PHP-Apache amortized request spikes across multiple worker processes, resulting in low relative variance (`cpu_cv` mean = 0.130).
   - Node.js processes synchronous CPU requests sequentially on a single thread. Ramping users creates immediate queuing, causing `cpu_cv` to jump to 0.317–0.711 (exceeding PHP-Apache training maximum of 0.384).
2. **Normalized Metric Inflation under Lower CPU Baselines:**
   - PHP-Apache operated at ~160m out of 500m.
   - Node.js operated at 15–50m out of 200m.
   - Denominator normalization $\max(\mu, 1.0)$ amplifies relative range, relative slope, and peak-to-mean ratio on Node.js, pushing features outside the PHP-Apache training envelope.
3. **Short Trace Transient Dominance (120s vs. 300s):**
   - In 120s runs, the warm-up step transition from idle (0.5m) to active work occupies a large fraction of the 8-sample window, causing `stable` to display an upward slope (`cpu_rel_slope = 0.605`), which the model classifies as `increasing`.
   - In `periodic`, 8 samples capture only half a cycle of an 80s sine wave, causing it to appear as a monotonic slope rather than an oscillation.
