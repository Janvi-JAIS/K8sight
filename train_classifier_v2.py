#!/usr/bin/env python3
"""
train_classifier_v2.py

Reproduces the V2 Workload Pattern Classifier training procedure:
  - Loads feature windows from dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2/feature_windows.csv
  - Splits data into 255 train and 93 test windows via split_mapping.json
  - Evaluates model candidates using 5-fold StratifiedGroupKFold grouped by run_id
  - Selects best candidate via out-of-fold macro-F1
  - Trains winning model on full 255 training windows
  - Evaluates locked test set (93 windows) exactly once
  - Saves all reproducible artifacts to classifier_output_v2_repro/
  - Preserves original classifier_output_v2 intact.
"""

import os
import sys
import json
import joblib
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, ExtraTreesClassifier
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    classification_report,
    confusion_matrix,
)

FEATURE_SET_ALL_16 = [
    "cpu_cv",
    "cpu_rel_range",
    "cpu_rel_slope",
    "cpu_trend_r2",
    "cpu_half_logratio",
    "cpu_peak_to_mean",
    "cpu_skew",
    "cpu_lag1_autocorr",
    "cpu_diff_std_rel",
    "cpu_max_abs_diff_rel",
    "cpu_zero_crossings",
    "cpu_lowfreq_power_frac",
    "cpu_hf_power_frac",
    "mem_rel_range",
    "mem_rel_slope",
    "mem_cpu_corr",
]

FEATURE_SET_PRUNED_15 = [f for f in FEATURE_SET_ALL_16 if f != "cpu_diff_std_rel"]

def main():
    root = Path(__file__).resolve().parent
    data_dir = root / "dataset_schema_v1" / "training_datasets" / "k8sight_cpu_memory_v2"
    out_dir = root / "classifier_output_v2_repro"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("==================================================================")
    print("REPRODUCING V2 WORKLOAD CLASSIFIER")
    print(f"Data directory: {data_dir}")
    print(f"Output directory: {out_dir}")
    print("==================================================================\n")

    # 1. Load data and split mapping
    windows_csv = data_dir / "feature_windows.csv"
    split_json = data_dir / "split_mapping.json"

    df = pd.read_csv(windows_csv)
    with open(split_json, "r", encoding="utf-8") as f:
        split_map = json.load(f)

    train_run_ids = set(split_map["train_runs"]["run_ids"])
    test_run_ids = set(split_map["test_runs"]["run_ids"])

    train_df = df[df["run_id"].isin(train_run_ids)].copy().reset_index(drop=True)
    test_df = df[df["run_id"].isin(test_run_ids)].copy().reset_index(drop=True)

    print(f"Loaded total windows: {len(df)}")
    print(f"Training windows: {len(train_df)} across {train_df['run_id'].nunique()} runs")
    print(f"Locked test windows: {len(test_df)} across {test_df['run_id'].nunique()} runs")
    assert len(train_df) == 255, f"Expected 255 train windows, got {len(train_df)}"
    assert len(test_df) == 93, f"Expected 93 test windows, got {len(test_df)}"

    target_col = "pattern"
    classes = sorted(train_df[target_col].unique())
    print(f"Target classes ({len(classes)}): {classes}\n")

    # 2. Setup 5-fold StratifiedGroupKFold on train_df
    sgkf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    X_train_full = train_df
    y_train_full = train_df[target_col]
    groups_train = train_df["run_id"]

    # Candidate models grid
    candidates = []
    for model_cls, model_name in [(RandomForestClassifier, "RandomForest"), (ExtraTreesClassifier, "ExtraTrees")]:
        for n_est in [200, 400]:
            for depth in [3, 5, 7, None]:
                for leaf in [1, 2, 4]:
                    for fset_name, fcols in [("all_16", FEATURE_SET_ALL_16), ("pruned_15", FEATURE_SET_PRUNED_15)]:
                        depth_str = f"d{depth}" if depth is not None else "dNone"
                        cand_id = f"{model_name}_n{n_est}_{depth_str}_leaf{leaf}_{fset_name}"
                        candidates.append({
                            "candidate_id": cand_id,
                            "model_cls": model_cls,
                            "kwargs": {
                                "n_estimators": n_est,
                                "max_depth": depth,
                                "min_samples_leaf": leaf,
                                "random_state": 42,
                                "n_jobs": -1,
                            },
                            "feature_set": fset_name,
                            "features": fcols,
                        })

    print(f"Evaluating {len(candidates)} candidates via 5-fold StratifiedGroupKFold...")
    cv_results = []
    oof_predictions_dict = {}

    for cand in candidates:
        cand_id = cand["candidate_id"]
        features = cand["features"]
        oof_preds = np.empty(len(train_df), dtype=object)
        fold_macro_f1s = []

        for fold, (train_idx, val_idx) in enumerate(sgkf.split(X_train_full, y_train_full, groups=groups_train)):
            X_tr, y_tr = train_df.iloc[train_idx][features], y_train_full.iloc[train_idx]
            X_val, y_val = train_df.iloc[val_idx][features], y_train_full.iloc[val_idx]

            clf = cand["model_cls"](**cand["kwargs"])
            clf.fit(X_tr, y_tr)
            preds = clf.predict(X_val)
            oof_preds[val_idx] = preds
            fold_macro_f1s.append(f1_score(y_val, preds, average="macro", zero_division=0))

        oof_f1 = f1_score(y_train_full, oof_preds, average="macro", zero_division=0)
        oof_acc = accuracy_score(y_train_full, oof_preds)
        oof_bal_acc = balanced_accuracy_score(y_train_full, oof_preds)
        mean_fold_f1 = float(np.mean(fold_macro_f1s))
        std_fold_f1 = float(np.std(fold_macro_f1s))

        cv_results.append({
            "candidate_id": cand_id,
            "feature_set": cand["feature_set"],
            "n_features": len(features),
            "oof_macro_f1": oof_f1,
            "oof_balanced_accuracy": oof_bal_acc,
            "oof_accuracy": oof_acc,
            "mean_fold_macro_f1": mean_fold_f1,
            "std_fold_macro_f1": std_fold_f1,
        })
        oof_predictions_dict[cand_id] = oof_preds

    cv_df = pd.DataFrame(cv_results).sort_values("oof_macro_f1", ascending=False).reset_index(drop=True)
    cv_df.to_csv(out_dir / "cv_summary.csv", index=False)
    print("Cross-validation summary saved.")

    best_candidate_meta = cv_df.iloc[0]
    best_candidate_id = best_candidate_meta["candidate_id"]
    print(f"\nWinning candidate: {best_candidate_id}")
    print(f"  OOF Macro-F1: {best_candidate_meta['oof_macro_f1']:.4f}")
    print(f"  OOF Balanced Accuracy: {best_candidate_meta['oof_balanced_accuracy']:.4f}")
    print(f"  OOF Accuracy: {best_candidate_meta['oof_accuracy']:.4f}")

    # Save OOF predictions for winning candidate
    best_cand_config = next(c for c in candidates if c["candidate_id"] == best_candidate_id)
    oof_df = train_df[["run_id", "window_id", target_col]].copy()
    oof_df["predicted_pattern"] = oof_predictions_dict[best_candidate_id]
    oof_df.to_csv(out_dir / "oof_predictions.csv", index=False)

    # 3. Train winning candidate on full 255 training windows
    features_used = best_cand_config["features"]
    final_clf = best_cand_config["model_cls"](**best_cand_config["kwargs"])
    final_clf.fit(train_df[features_used], train_df[target_col])

    # Save reproduced model
    model_path = out_dir / "workload_classifier.joblib"
    joblib.dump(final_clf, model_path)
    print(f"Reproduced model serialized to {model_path}")

    # Save feature importances
    if hasattr(final_clf, "feature_importances_"):
        fi_df = pd.DataFrame({
            "feature": features_used,
            "importance": final_clf.feature_importances_,
        }).sort_values("importance", ascending=False)
        fi_df.to_csv(out_dir / "feature_importances.csv", index=False)

    # 4. Evaluate locked test set (93 windows) exactly once
    X_test = test_df[features_used]
    y_test = test_df[target_col]
    test_preds = final_clf.predict(X_test)

    test_acc = accuracy_score(y_test, test_preds)
    test_bal_acc = balanced_accuracy_score(y_test, test_preds)
    test_macro_f1 = f1_score(y_test, test_preds, average="macro", zero_division=0)
    test_weighted_f1 = f1_score(y_test, test_preds, average="weighted", zero_division=0)
    report_dict = classification_report(y_test, test_preds, output_dict=True, zero_division=0)
    report_text = classification_report(y_test, test_preds, zero_division=0)
    cm = confusion_matrix(y_test, test_preds, labels=classes)

    # Per-run metrics on test set
    test_df_eval = test_df.copy()
    test_df_eval["prediction"] = test_preds
    per_run = []
    for r_id, grp in test_df_eval.groupby("run_id"):
        r_acc = accuracy_score(grp[target_col], grp["prediction"])
        per_run.append({
            "run_id": r_id,
            "pattern": grp[target_col].iloc[0],
            "n_samples": len(grp),
            "accuracy": r_acc,
        })
    per_run_df = pd.DataFrame(per_run)
    per_run_df.to_csv(out_dir / "per_run_metrics.csv", index=False)

    # Save test classification report and confusion matrix
    with open(out_dir / "test_classification_report.txt", "w", encoding="utf-8") as f:
        f.write(report_text)

    cm_df = pd.DataFrame(cm, index=classes, columns=classes)
    cm_df.to_csv(out_dir / "test_confusion_matrix.csv")

    test_metrics = {
        "model_id": best_candidate_id,
        "feature_set": best_cand_config["feature_set"],
        "features_used": features_used,
        "cross_validation": {
            "scheme": "StratifiedGroupKFold",
            "n_splits": 5,
            "group_variable": "run_id",
            "oof_macro_f1": float(best_candidate_meta["oof_macro_f1"]),
            "oof_balanced_accuracy": float(best_candidate_meta["oof_balanced_accuracy"]),
            "oof_accuracy": float(best_candidate_meta["oof_accuracy"]),
        },
        "final_test_metrics": {
            "n_test_samples": len(test_df),
            "accuracy": float(test_acc),
            "balanced_accuracy": float(test_bal_acc),
            "macro_f1": float(test_macro_f1),
            "weighted_f1": float(test_weighted_f1),
            "class_report": report_dict,
        },
    }
    with open(out_dir / "test_metrics.json", "w", encoding="utf-8") as f:
        json.dump(test_metrics, f, indent=2)

    print("\n--- FINAL TEST EVALUATION (Locked Test Set: 93 windows) ---")
    print(f"Reproduced Test Accuracy: {test_acc * 100:.2f}% (Reference: 73.12%)")
    print(f"Reproduced Test Macro-F1: {test_macro_f1:.4f} (Reference: 0.7317)")
    print(f"Reproduced Test Balanced Accuracy: {test_bal_acc:.4f} (Reference: 0.7281)")
    print("\nClassification Report:\n" + report_text)

    # Check differences against reference
    ref_metrics_path = root / "classifier_output_v2" / "test_metrics.json"
    if ref_metrics_path.exists():
        with open(ref_metrics_path, "r", encoding="utf-8") as f:
            ref = json.load(f)
        ref_acc = ref["final_test_metrics"]["accuracy"]
        ref_f1 = ref["final_test_metrics"]["macro_f1"]
        print("Comparison against published classifier_output_v2:")
        print(f"  Accuracy: Reproduced {test_acc*100:.2f}% vs Published {ref_acc*100:.2f}% (delta: {(test_acc-ref_acc)*100:+.2f}%)")
        print(f"  Macro-F1: Reproduced {test_macro_f1:.4f} vs Published {ref_f1:.4f} (delta: {test_macro_f1-ref_f1:+.4f})")

    # Generate experiment manifest
    manifest = {
        "experiment_name": "k8sight_classifier_v2_reproduction",
        "random_seed": 42,
        "cv_folds": 5,
        "cv_grouping": "run_id",
        "train_runs": len(train_run_ids),
        "train_windows": len(train_df),
        "test_runs": len(test_run_ids),
        "test_windows": len(test_df),
        "winning_candidate_id": best_candidate_id,
        "winning_features": features_used,
        "reproduced_accuracy": float(test_acc),
        "reproduced_macro_f1": float(test_macro_f1),
    }
    with open(out_dir / "experiment_manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

if __name__ == "__main__":
    main()
