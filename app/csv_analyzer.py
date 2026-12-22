"""
File: app/csv_analyzer.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: In-memory CSV/Excel portfolio validator, RBI SMA DPD bucketer, EWS-001..EWS-008 rule evaluator,
         and calibrated 30-day forward PD scorer.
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
    if dpd <= 89:
        return "61-89 DPD (SMA-2)"
    return "90+ DPD (NPA)"


def _assign_risk_band(prob: float | None) -> str:
    if prob is None or pd.isna(prob):
        return "Not Scored"
    if prob >= 0.45:
        return "Critical Risk"
    if prob >= 0.25:
        return "High Risk"
    if prob >= 0.12:
        return "Moderate Risk"
    return "Low Risk"


def prepare_uploaded_portfolio(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Validates, buckets, evaluates RBI-aligned EWS rules, and scores eligible (<30 DPD) loans in volatile session RAM."""
    if raw_df is None or raw_df.empty:
        raise ValueError("Uploaded file is empty. Provide at least one loan row.")

    df = raw_df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")

    df["loan_id"] = df["loan_id"].replace(r"^\s*$", np.nan, regex=True)
    if df["loan_id"].isna().any():
        raise ValueError("UAT-001 Violation: Blank or missing loan_id detected in uploaded file.")
    df["loan_id"] = df["loan_id"].astype(str).str.strip()

    dpd_num = pd.to_numeric(df["dpd"], errors="coerce")
    if dpd_num.isna().any() or not np.isfinite(dpd_num).all():
        raise ValueError("UAT-001 Violation: Non-numeric, blank, or infinite DPD detected in uploaded file.")
    if (dpd_num % 1 != 0).any():
        raise ValueError("UAT-001 Violation: DPD must be an integer (fractional DPD detected).")
    df["dpd"] = dpd_num.astype(int)

    pos_num = pd.to_numeric(df["outstanding_principal"], errors="coerce")
    if pos_num.isna().any() or not np.isfinite(pos_num).all():
        raise ValueError("UAT-001 Violation: Non-numeric, blank, or infinite outstanding_principal detected in uploaded file.")
    df["outstanding_principal"] = pos_num.astype(float)

    if (df["dpd"] < 0).any() or (df["outstanding_principal"] < 0).any():
        raise ValueError("UAT-001 Violation: Negative DPD or outstanding_principal detected in uploaded file.")

    if "overdue_amount" in df.columns:
        ovd_num = pd.to_numeric(df["overdue_amount"], errors="coerce")
        if ovd_num.isna().any() or not np.isfinite(ovd_num).all():
            raise ValueError("UAT-001 Violation: Non-numeric, blank, or infinite overdue_amount detected in uploaded file.")
        df["overdue_amount"] = ovd_num.astype(float)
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
    restructured_flag = (
        df["restructured_flag"].astype(str).str.upper().isin(["Y", "YES", "TRUE", "1"])
        if "restructured_flag" in df.columns
        else pd.Series(False, index=df.index)
    )

    df["dpd_bucket"] = df["dpd"].apply(_assign_dpd_bucket)

    # Strictly RBI SMA-aligned Early Warning Signals (EWS-001 to EWS-008)
    ews_tags: list[str] = []
    for idx in df.index:
        dpd_v = int(df.at[idx, "dpd"])
        b_v = int(bounces.at[idx])
        bd_v = int(bureau_drop.at[idx])
        u_v = float(util_pct.at[idx])
        pos_v = float(df.at[idx, "outstanding_principal"])
        ovd_v = float(df.at[idx, "overdue_amount"])
        rest_v = bool(restructured_flag.at[idx])

        if ovd_v > pos_v and pos_v > 0:
            ews_tags.append("EWS-008: Restructured / DQ Anomaly Watch (Overdue exceeds POS)")
        elif dpd_v >= 90:
            ews_tags.append(f"EWS-005: NPA 90+ Breach (DPD = {dpd_v} days >= 90 NPA threshold)")
        elif 61 <= dpd_v <= 89:
            ews_tags.append(f"EWS-004: SMA-2 Critical Pre-NPA Stress (DPD = {dpd_v} days in 61-89 SMA-2 window)")
        elif 31 <= dpd_v <= 60:
            ews_tags.append(f"EWS-003: SMA-1 Roll-Forward Stress (DPD = {dpd_v} days in 31-60 SMA-1 window)")
        elif dpd_v < 30 and (b_v >= 2 or u_v >= 90.0):
            ews_tags.append(
                f"EWS-001: Pre-Delinquency / Repeated EMI Bounce (DPD = {dpd_v} days < 30, Bounces = {b_v}, Util = {u_v:.0f}%)"
            )
        elif 1 <= dpd_v <= 30:
            ews_tags.append(f"EWS-002: SMA-0 Early Overdue Watch (DPD = {dpd_v} days in 1-30 SMA-0 window)")
        elif pos_v >= 750000.0 and (bd_v >= 25 or u_v >= 75.0):
            ews_tags.append(
                f"EWS-006: High Exposure Concentration (POS = INR {pos_v:,.0f} with Bureau Drop {bd_v} pts)"
            )
        elif bd_v >= 35:
            ews_tags.append(f"EWS-007: Bureau / Payment Velocity Stress (Bureau Score Drop = {bd_v} pts)")
        elif rest_v:
            ews_tags.append("EWS-008: Restructured Watch (Active restructuring monitoring)")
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
    logit = np.clip(logit, -50.0, 50.0)
    probs = 1.0 / (1.0 + np.exp(-logit))
    df["risk_probability"] = np.where(df["dpd"] < 30, np.round(probs, 4), np.nan)
    df["risk_band"] = df["risk_probability"].apply(_assign_risk_band)

    return df