"""
File: python/train_baseline_model.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Train & validate baseline (Logistic Regression) and challenger (HistGradientBoosting)
         PD models predicting 30-day forward 30+ DPD transition on synthetic portfolio data.
Governance: Enforces BRD Sec 9.3 (no leakage, calibration check, synthetic disclaimer, model artifact).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

FEATURE_PATH = Path("data/features/pd_training_features.csv")
ARTIFACT_DIR = Path("deployment/models")
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

MODEL_VERSION = "PD_BASELINE_LR_v1.0_SYNTH"

NUMERIC_FEATURES = [
    "dpd_at_score_date",
    "overdue_at_score_date",
    "principal_at_score_date",
    "months_on_book",
    "sanctioned_amount",
    "interest_rate_pa",
    "tenor_months",
    "emi_amount",
    "is_restructured",
    "principal_utilization_ratio",
    "overdue_to_emi_ratio",
    "bounce_count_90d",
    "partial_count_90d",
    "payment_ratio_3m",
    "outreach_count_prior",
    "broken_ptp_prior",
]

CATEGORICAL_FEATURES = [
    "product_family",
    "acquisition_channel",
    "region",
    "employment_type",
    "income_band",
    "bureau_score_band",
]


def ks_statistic(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    df_ks = pd.DataFrame({"y": y_true, "p": y_prob}).sort_values("p", ascending=False)
    df_ks["cum_event"] = (df_ks["y"] == 1).cumsum() / max(1, (df_ks["y"] == 1).sum())
    df_ks["cum_non_event"] = (df_ks["y"] == 0).cumsum() / max(1, (df_ks["y"] == 0).sum())
    return float(np.max(np.abs(df_ks["cum_event"] - df_ks["cum_non_event"])))


def build_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline([
                    ("impute", SimpleImputer(strategy="median")),
                    ("scale", StandardScaler()),
                ]),
                NUMERIC_FEATURES,
            ),
            (
                "cat",
                Pipeline([
                    ("impute", SimpleImputer(strategy="most_frequent")),
                    ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                ]),
                CATEGORICAL_FEATURES,
            ),
        ]
    )


def main():
    if not FEATURE_PATH.exists():
        raise FileNotFoundError(f"Feature matrix not found at {FEATURE_PATH}. Run build_features.py first.")

    df = pd.read_csv(FEATURE_PATH)
    X = df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y = df["target_30plus_30d"].values

    # Stratified holdout split (80/20) for synthetic single-cycle baseline;
    # multi-month production datasets must use strict out-of-time cutoffs (BRD Sec 9.2).
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )

    # 1. Interpretable Baseline: Calibrated Logistic Regression
    base_lr = Pipeline([
        ("prep", build_preprocessor()),
        ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
    ])
    calibrated_lr = CalibratedClassifierCV(base_lr, method="sigmoid", cv=3)
    calibrated_lr.fit(X_train, y_train)
    lr_probs = calibrated_lr.predict_proba(X_test)[:, 1]

    # 2. Challenger Model: HistGradientBoosting
    challenger_gbdt = Pipeline([
        ("prep", build_preprocessor()),
        ("clf", HistGradientBoostingClassifier(max_depth=4, learning_rate=0.05, max_iter=150, random_state=42)),
    ])
    challenger_gbdt.fit(X_train, y_train)
    gbdt_probs = challenger_gbdt.predict_proba(X_test)[:, 1]

    metrics = {
        "model_version": MODEL_VERSION,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "is_synthetic_data": True,
        "disclaimer": "Trained on 100% synthetic data for architectural demonstration only; requires formal Model Risk validation before production use.",
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "positive_rate_test": round(float(y_test.mean()), 4),
        "baseline_logistic_regression": {
            "roc_auc": round(float(roc_auc_score(y_test, lr_probs)), 4),
            "pr_auc": round(float(average_precision_score(y_test, lr_probs)), 4),
            "brier_score": round(float(brier_score_loss(y_test, lr_probs)), 4),
            "ks_statistic": round(ks_statistic(y_test, lr_probs), 4),
        },
        "challenger_gbdt": {
            "roc_auc": round(float(roc_auc_score(y_test, gbdt_probs)), 4),
            "pr_auc": round(float(average_precision_score(y_test, gbdt_probs)), 4),
            "brier_score": round(float(brier_score_loss(y_test, gbdt_probs)), 4),
            "ks_statistic": round(ks_statistic(y_test, gbdt_probs), 4),
        },
        "features": {
            "numeric": NUMERIC_FEATURES,
            "categorical": CATEGORICAL_FEATURES,
        },
    }

    # Save baseline model artifact & governance metadata
    model_file = ARTIFACT_DIR / f"{MODEL_VERSION}.joblib"
    meta_file = ARTIFACT_DIR / f"{MODEL_VERSION}_metrics.json"
    joblib.dump(calibrated_lr, model_file)
    meta_file.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    print("=== CR-EWIS PD Model Validation Summary (Synthetic Holdout) ===")
    print(f"Baseline LR  -> ROC-AUC: {metrics['baseline_logistic_regression']['roc_auc']} | "
          f"PR-AUC: {metrics['baseline_logistic_regression']['pr_auc']} | "
          f"KS: {metrics['baseline_logistic_regression']['ks_statistic']} | "
          f"Brier: {metrics['baseline_logistic_regression']['brier_score']}")
    print(f"Challenger   -> ROC-AUC: {metrics['challenger_gbdt']['roc_auc']} | "
          f"PR-AUC: {metrics['challenger_gbdt']['pr_auc']} | "
          f"KS: {metrics['challenger_gbdt']['ks_statistic']} | "
          f"Brier: {metrics['challenger_gbdt']['brier_score']}")
    print(f"Saved model artifact: {model_file}")


if __name__ == "__main__":
    main()