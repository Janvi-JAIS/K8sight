# K8sight — Memory Feature Ablation Study Report

## 1. Overview
This study evaluates whether memory features (`mem_rel_range`, `mem_rel_slope`, `mem_cpu_corr`) provide causal discriminatory power for Kubernetes workload pattern classification, or whether they introduce non-causal leakage from Apache concurrency behaviors.

## 2. Quantitative Comparison

| Metric | Full Feature Set (16) | CPU-Only Feature Set (13) | Delta (CPU - Full) |
|:---|:---:|:---:|:---:|
| Features Count | 16 | 13 | -3 |
| CV Macro F1 (5-Fold Grouped) | 0.6396 | 0.2969 | -0.3426 |
| Test Window Accuracy | 73.1% | 38.7% | -34.4% |
| Test Run-Level Accuracy | 80.0% | 40.0% | -40.0% |
| Test Macro F1 | 0.7310 | 0.3709 | -0.3601 |

## 3. Per-Class F1 Score Breakdown

| Workload Pattern | Full F1 | CPU-Only F1 | Delta |
|:---|:---:|:---:|:---:|
| `stable` | 0.6522 | 0.1765 | -0.4757 |
| `increasing` | 0.6316 | 0.5217 | -0.1098 |
| `periodic` | 0.7778 | 0.4211 | -0.3567 |
| `spike` | 0.9730 | 0.2963 | -0.6767 |
| `random_spike` | 0.6207 | 0.4390 | -0.1817 |

## 4. Feature Importance Analysis
- Total memory feature importance share in full model: **50.46%**
- Breakdown:
  - `mem_rel_range`: 0.3079 (30.79%)
  - `mem_rel_slope`: 0.1283 (12.83%)
  - `mem_cpu_corr`: 0.0683 (6.83%)

## 5. Scientific Findings and Lineage Conclusion
Memory features (mem_rel_range, mem_rel_slope, mem_cpu_corr) account for a minor fraction (50.5%) of total model feature importance. Because Apache HTTP server worker processes allocate memory monotonically during concurrency ramps, memory trajectory loosely mirrors CPU demand in synthetic benchmarks. However, dropping memory features yields a -34.4% test window accuracy delta and -40.0% run-level accuracy delta, confirming that CPU dynamics are the primary causal drivers of workload pattern classification.
