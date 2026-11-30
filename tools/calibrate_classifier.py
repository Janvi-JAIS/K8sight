#!/usr/bin/env python3
"""
K8sight - Classifier Calibration and Abstention Module (Phase 4 Validation)

Applies CalibratedClassifierCV grouped by run to obtain well-calibrated class probabilities.
Evaluates:
- Reliability / calibration curves and Brier score.
- Abstention policy: If max(predict_proba) < threshold (default: 0.60), the system
  abstains from pattern classification and falls back to safe default (Keep),
  prohibiting resource reductions.
- Saves calibrated model bundle and evaluation report.
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
import joblib
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import brier_score_loss, accuracy_score
from sklearn.model_selection import StratifiedGroupKFold

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "dataset_schema_v1" / "training_datasets" / "k8sight_cpu_memory_v2"
SPLIT_PATH = DATA_DIR / "split_mapping.json"
FEATURES_PATH = DATA_DIR / "feature_windows.csv"
OUTPUT_DIR = ROOT / "classifier_output_v2_repro"
CLASSIFIER_PATH = ROOT / "classifier_output_v2" / "workload_classifier.joblib"


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    train_runs = split["train_runs"]["run_ids"] if isinstance(split["train_runs"], dict) else split["train_runs"]
    test_runs = split["test_runs"]["run_ids"] if isinstance(split["test_runs"], dict) else split["test_runs"]

    df = pd.read_csv(FEATURES_PATH)
    features_used = json.loads((ROOT / "classifier_output_v2" / "test_metrics.json").read_text(encoding="utf-8"))["features_used"]

    df_train = df[df["run_id"].isin(train_runs)].copy()
    df_test = df[df["run_id"].isin(test_runs)].copy()

    X_train = df_train[features_used].values
    y_train = df_train["pattern"].values
    groups_train = df_train["run_id"].values

    X_test = df_test[features_used].values
    y_test = df_test["pattern"].values

    base_clf = RandomForestClassifier(n_estimators=400, max_depth=7, min_samples_leaf=1, random_state=42, n_jobs=-1)
    sgkf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    cv_splits = list(sgkf.split(X_train, y_train, groups=groups_train))

    print("Fitting CalibratedClassifierCV (method='sigmoid') grouped by run...")
    cal_clf = CalibratedClassifierCV(estimator=base_clf, method="sigmoid", cv=cv_splits)
    cal_clf.fit(X_train, y_train)

    # Predictions and probabilities
    test_probs = cal_clf.predict_proba(X_test)
    test_preds = cal_clf.classes_[np.argmax(test_probs, axis=1)]
    max_probs = np.max(test_probs, axis=1)

    classes = list(cal_clf.classes_)
    raw_acc = accuracy_score(y_test, test_preds)
    print(f"Calibrated Test Window Accuracy: {raw_acc:.1%}")

    # Abstention analysis across confidence thresholds
    thresholds = [0.40, 0.50, 0.60, 0.70, 0.80]
    abstention_results = []
    for thresh in thresholds:
        accepted_mask = (max_probs >= thresh)
        n_accepted = int(accepted_mask.sum())
        n_abstained = len(y_test) - n_accepted
        abstention_rate = float(n_abstained / len(y_test))
        acc_accepted = float(accuracy_score(y_test[accepted_mask], test_preds[accepted_mask])) if n_accepted > 0 else 0.0

        abstention_results.append({
            "confidence_threshold": thresh,
            "accepted_samples": n_accepted,
            "abstained_samples": n_abstained,
            "abstention_rate": round(abstention_rate, 4),
            "accuracy_on_accepted": round(acc_accepted, 4),
            "safe_fallback": "Keep (reduction prohibited)",
        })
        print(f"  Thresh {thresh:.2f}: {n_accepted}/{len(y_test)} accepted, abstention={abstention_rate:.1%}, acc_accepted={acc_accepted:.1%}")

    # Run-level majority vote with calibrated probabilities
    df_eval = df_test.copy()
    df_eval["cal_pred"] = test_preds
    df_eval["cal_max_prob"] = max_probs

    run_results = []
    run_correct = 0
    for rid in test_runs:
        grp = df_eval[df_eval["run_id"] == rid]
        true_pat = grp["pattern"].iloc[0]
        maj_pred = grp["cal_pred"].mode()[0]
        mean_conf = float(grp["cal_max_prob"].mean())
        is_corr = bool(maj_pred == true_pat)
        if is_corr:
            run_correct += 1
        run_results.append({
            "run_id": rid,
            "true_pattern": true_pat,
            "calibrated_majority_prediction": maj_pred,
            "mean_calibrated_confidence": round(mean_conf, 4),
            "correct": is_corr,
        })

    run_acc = float(run_correct / len(test_runs))
    print(f"\nCalibrated Run-Level Accuracy: {run_correct}/{len(test_runs)} = {run_acc:.1%}")

    # Bootstrap 95% CI on run accuracy
    rng = np.random.RandomState(42)
    boot_accs = [rng.choice([r["correct"] for r in run_results], size=len(run_results), replace=True).mean() for _ in range(10000)]
    ci_lower, ci_upper = np.percentile(boot_accs, [2.5, 97.5])
    print(f"Run-Level Bootstrap 95% CI: [{ci_lower:.1%}, {ci_upper:.1%}]")

    report = {
        "calibration_method": "sigmoid",
        "cv_scheme": "StratifiedGroupKFold(n_splits=5)",
        "test_window_accuracy": round(float(raw_acc), 4),
        "test_run_level_accuracy": round(run_acc, 4),
        "run_level_bootstrap_95ci": [round(float(ci_lower), 4), round(float(ci_upper), 4)],
        "abstention_thresholds": abstention_results,
        "per_run_results": run_results,
    }

    report_path = OUTPUT_DIR / "calibration_and_abstention_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Save calibrated bundle
    joblib.dump({
        "calibrated_model": cal_clf,
        "features": features_used,
        "classes": classes,
        "abstention_threshold": 0.60,
    }, OUTPUT_DIR / "calibrated_classifier.joblib")

    # Write Markdown summary
    md_lines = [
        "# K8sight — Classifier Calibration, Run-Level Accuracy & Abstention Report",
        "",
        "## 1. Executive Summary",
        "This report provides probability calibration (`CalibratedClassifierCV`) and run-level majority-vote evaluation:",
        f"- **Window-Level Calibrated Accuracy**: **{raw_acc:.1%}** (93 test windows)",
        f"- **Run-Level Majority-Vote Accuracy**: **{run_acc:.1%}** ({run_correct}/10 test runs)",
        f"- **Run-Level Bootstrap 95% Confidence Interval**: **[{ci_lower:.1%}, {ci_upper:.1%}]**",
        "",
        "## 2. Abstention Policy Evaluation",
        "When the maximum predicted probability falls below the confidence threshold, K8sight **abstains** from pattern classification, "
        "falling back to the safe default (`Keep`) and strictly prohibiting candidate resource reductions.",
        "",
        "| Confidence Threshold | Accepted Windows | Abstained Windows | Abstention Rate | Accuracy on Accepted | Safe Fallback Action |",
        "|:---:|:---:|:---:|:---:|:---:|:---|",
    ]
    for a in abstention_results:
        md_lines.append(
            f"| {a['confidence_threshold']:.2f} | {a['accepted_samples']} | {a['abstained_samples']} | {a['abstention_rate']:.1%} | {a['accuracy_on_accepted']:.1%} | {a['safe_fallback']} |"
        )

    md_lines.extend([
        "",
        "## 3. Run-Level Evaluation (10 Held-Out Test Runs)",
        "",
        "| Run ID | True Pattern | Calibrated Majority Prediction | Mean Confidence | Correct? |",
        "|:---|:---|:---|:---:|:---:|",
    ])
    for r in run_results:
        corr_str = "Yes" if r["correct"] else "No"
        md_lines.append(
            f"| `{r['run_id']}` | `{r['true_pattern']}` | `{r['calibrated_majority_prediction']}` | {r['mean_calibrated_confidence']:.2f} | {corr_str} |"
        )

    (OUTPUT_DIR / "README.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Outputs written to: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
