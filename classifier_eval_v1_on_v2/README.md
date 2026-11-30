# V1 Classifier Evaluation on V2 Expanded Dataset

## Evaluation Summary
- **Model Evaluated**: `classifier_output_v1/workload_classifier.joblib`
- **Evaluated Dataset**: `dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2`
- **Evaluation Type**: Non-destructive out-of-sample evaluation on held-out test split (10 runs / 93 windows)
- **Zero Retraining**: Model weights and artifacts were left strictly untouched.

## Overall Performance on V2 Test Split
- **Test Samples**: 93 windows across 10 runs (2 runs per class)
- **Accuracy**: 0.6667 (66.67%)
- **Balanced Accuracy**: 0.6708 (67.08%)
- **Macro-F1 Score**: 0.6775
- **Weighted-F1 Score**: 0.6767

## Sub-Partition Breakdown
- **V1 Held-Out Test Windows** (5 runs from original split, 48 windows):
  - Accuracy: 75.00%
  - Macro-F1: 0.7352
- **Day 7 Unseen Test Windows** (5 newly collected runs, 45 windows):
  - Accuracy: 57.78%
  - Macro-F1: 0.5914

## Classification Report
```
              precision    recall  f1-score   support

      stable     0.9000    0.4737    0.6207        19
  increasing     0.8824    0.8333    0.8571        18
    periodic     0.6875    0.5789    0.6286        19
       spike     0.9167    0.5789    0.7097        19
random_spike     0.4211    0.8889    0.5714        18

    accuracy                         0.6667        93
   macro avg     0.7615    0.6708    0.6775        93
weighted avg     0.7639    0.6667    0.6767        93

```

## Confusion Matrix
| True \ Pred | stable | increasing | periodic | spike | random_spike |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `stable` | 9 | 2 | 0 | 0 | 8 |
| `increasing` | 0 | 15 | 3 | 0 | 0 |
| `periodic` | 0 | 0 | 11 | 0 | 8 |
| `spike` | 0 | 0 | 2 | 11 | 6 |
| `random_spike` | 1 | 0 | 0 | 1 | 16 |
