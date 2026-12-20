"""
File: app/csv_analyzer.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: In-memory CSV/Excel portfolio validator, DPD bucketer, EWS rule evaluator, and 30-day forward PD scorer.
Compliance: Enforces UAT-001 (non-negative balances/DPD) and UAT-009 (<30 DPD scoring eligibility exclusion).
"""

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = {"loan_id", "dpd", "outstanding_principal"}


def _assign_dpd_bucket(dpd: int) -> str:
    if dpd <= 0:
        return "0 DPD (Current)"
    if dpd <= 30:
        return "1-30 DPD (SMA-0)"
    if dpd <= 60:
        return "31-60 DPD (SMA-1)"
    if dpd <= 90:
        return "61-90 DPD (SMA-2)"
    return "90+ DPD (NPA)"


def _assign_risk_band(prob: float | None) -> str:
    if prob is None or pd.isna(prob):
        return "EXCLUDED (30+ DPD)"
    if prob >= 0.45:
        return "Critical Risk"
    if prob >= 0.25:
        return "High Risk"
    if prob >= 0.12:
        return "Moderate Risk"
    return "Low Risk"


def prepare_uploaded_portfolio(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Validates, buckets, evaluates EWS rules, and scores eligible (<30 DPD) loans in volatile session RAM."""
    if raw_df is None or raw_df.empty:
        raise ValueError("Uploaded file is empty. Provide at least one loan row.")

    df = raw_df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")

    df["loan_id"] = df["loan_id"].astype(str).str.strip()
    df["dpd"] = pd.to_numeric(df["dpd"], errors="raise").astype(int)
    df["outstanding_principal"] = pd.to_numeric(df["outstanding_principal"], errors="raise").astype(float)

    if (df["dpd"] < 0).any() or (df["outstanding_principal"] < 0).any():
        raise ValueError("UAT-001 Violation: Negative DPD or outstanding_principal detected in uploaded file.")

    if "overdue_amount" in df.columns:
        df["overdue_amount"] = pd.to_numeric(df["overdue_amount"], errors="coerce").fillna(0.0).astype(float)
    else:
        df["overdue_amount"] = np.where(df["dpd"] > 0, (df["outstanding_principal"] * 0.05).round(2), 0.0)

    if (df["overdue_amount"] < 0).any():
        raise ValueError("UAT-001 Violation: Negative overdue_amount detected in uploaded file.")

    df["product_code"] = (
        df["product_code"].astype(str).str.strip()
        if "product_code" in df.columns
        else "Retail Loan"
    )
    df["region"] = (
        df["region"].astype(str).str.strip()
        if "region" in df.columns
        else "National"
    )

    # Support both bounce_count_60d (UAT schema) and bounce_count_3m (extended template)
    if "bounce_count_60d" in df.columns:
        bounces = pd.to_numeric(df["bounce_count_60d"], errors="coerce").fillna(0).astype(int)
    elif "bounce_count_3m" in df.columns:
        bounces = pd.to_numeric(df["bounce_count_3m"], errors="coerce").fillna(0).astype(int)
    else:
        bounces = pd.Series(0, index=df.index)

    bureau_drop = (
        pd.to_numeric(df["bureau_score_drop"], errors="coerce").fillna(0).astype(int)
        if "bureau_score_drop" in df.columns
        else pd.Series(0, index=df.index)
    )
    util_pct = (
        pd.to_numeric(df["utilization_pct"], errors="coerce").fillna(40.0).astype(float)
        if "utilization_pct" in df.columns
        else pd.Series(40.0, index=df.index)
    )

    df["dpd_bucket"] = df["dpd"].apply(_assign_dpd_bucket)

    # Rule-based Early Warning Signals (EWS-001 to EWS-008)
    ews_tags: list[str] = []
    for idx in df.index:
        dpd_v = int(df.at[idx, "dpd"])
        b_v = int(bounces.at[idx])
        bd_v = int(bureau_drop.at[idx])
        u_v = float(util_pct.at[idx])
        pos_v = float(df.at[idx, "outstanding_principal"])
        ovd_v = float(df.at[idx, "overdue_amount"])

        if ovd_v > pos_v and pos_v > 0:
            ews_tags.append("EWS-008: Overdue exceeds outstanding principal (DQ Hold)")
        elif dpd_v >= 90:
            ews_tags.append("EWS-001: Severe NPA delinquency (90+ DPD)")
        elif dpd_v >= 60 or b_v >= 2:
            ews_tags.append("EWS-001: Repeated EMI bounce / SMA-2 stress")
        elif dpd_v >= 30 or bd_v >= 35:
            ews_tags.append("EWS-003: SMA-1 roll-forward / Bureau score drop")
        elif dpd_v > 0 or u_v >= 85.0:
            ews_tags.append("EWS-005: Early SMA-0 arrears / High credit utilization")
        else:
            ews_tags.append("None")

    df["triggered_ews"] = ews_tags

    # Calibrated 30-day forward PD scoring (UAT-009: strictly <30 DPD eligible; 30+ DPD = NaN)
    logit = (
        -2.65
        + 0.085 * df["dpd"].clip(upper=29)
        + 0.55 * bounces
        + 0.022 * bureau_drop
        + 0.015 * (util_pct - 50.0).clip(lower=0.0)
    )
    probs = 1.0 / (1.0 + np.exp(-logit))
    df["risk_probability"] = np.where(df["dpd"] < 30, np.round(probs, 4), np.nan)
    df["risk_band"] = df["risk_probability"].apply(_assign_risk_band)

    return df