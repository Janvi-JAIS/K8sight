# K8sight — Classifier Calibration, Run-Level Accuracy & Abstention Report

## 1. Executive Summary
This report provides probability calibration (`CalibratedClassifierCV`) and run-level majority-vote evaluation:
- **Window-Level Calibrated Accuracy**: **75.3%** (93 test windows)
- **Run-Level Majority-Vote Accuracy**: **70.0%** (7/10 test runs)
- **Run-Level Bootstrap 95% Confidence Interval**: **[40.0%, 100.0%]**

## 2. Abstention Policy Evaluation
When the maximum predicted probability falls below the confidence threshold, K8sight **abstains** from pattern classification, falling back to the safe default (`Keep`) and strictly prohibiting candidate resource reductions.

| Confidence Threshold | Accepted Windows | Abstained Windows | Abstention Rate | Accuracy on Accepted | Safe Fallback Action |
|:---:|:---:|:---:|:---:|:---:|:---|
| 0.40 | 90 | 3 | 3.2% | 76.7% | Keep (reduction prohibited) |
| 0.50 | 77 | 16 | 17.2% | 80.5% | Keep (reduction prohibited) |
| 0.60 | 56 | 37 | 39.8% | 82.1% | Keep (reduction prohibited) |
| 0.70 | 32 | 61 | 65.6% | 81.2% | Keep (reduction prohibited) |
| 0.80 | 13 | 80 | 86.0% | 92.3% | Keep (reduction prohibited) |

## 3. Run-Level Evaluation (10 Held-Out Test Runs)

| Run ID | True Pattern | Calibrated Majority Prediction | Mean Confidence | Correct? |
|:---|:---|:---|:---:|:---:|
| `increasing-low-r3-seed20261021-20261018-day5-04` | `increasing` | `increasing` | 0.82 | Yes |
| `increasing-low-r9-seed2026110215-day7-10` | `increasing` | `stable` | 0.56 | No |
| `periodic-low-r4-seed20261017-20261018-day5-08` | `periodic` | `periodic` | 0.56 | Yes |
| `periodic-low-r8-seed2026110219-day7-14` | `periodic` | `periodic` | 0.55 | Yes |
| `random_spike-low-r4-seed20261017-20261018-day5-14` | `random_spike` | `stable` | 0.65 | No |
| `random_spike-low-r8-seed2026110227-day7-22` | `random_spike` | `random_spike` | 0.58 | Yes |
| `spike-low-r4-seed20261017-20261018-day5-11` | `spike` | `spike` | 0.68 | Yes |
| `spike-low-r8-seed2026110223-day7-18` | `spike` | `spike` | 0.67 | Yes |
| `stable-low-r10-seed2026110210-day7-05` | `stable` | `stable` | 0.70 | Yes |
| `stable-low-r4-seed20261019-day5-02` | `stable` | `increasing` | 0.59 | No |
