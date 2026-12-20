import numpy as np
import pandas as pd

REQUIRED_COLUMNS = {"loan_id", "dpd", "outstanding_principal"}

COLUMN_ALIASES = {
    "account_id": "loan_id",
    "loan_account_no": "loan_id",
    "days_past_due": "dpd",
    "pos": "outstanding_principal",
    "principal_outstanding": "outstanding_principal",
    "overdue": "overdue_amount",
    "product": "product_code",
    "zone": "region",
}


def assign_dpd_bucket(dpd: int) -> str:
    if dpd <= 0:
        return "0 DPD (Current)"
    if dpd <= 30:
        return "1-30 DPD (SMA-0)"
    if dpd <= 60:
        return "31-60 DPD (SMA-1)"
    if dpd <= 90:
        return "61-90 DPD (SMA-2)"
    return "90+ DPD (NPA)"


def _num_col(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce").fillna(default)
    return pd.Series(default, index=df.index, dtype=float)


def _str_col(df: pd.DataFrame, col: str, default: str) -> pd.Series:
    if col in df.columns:
        return df[col].fillna(default).astype(str).str.strip()
    return pd.Series(default, index=df.index, dtype=str)


def prepare_uploaded_portfolio(df: pd.DataFrame) -> pd.DataFrame:
    cleaned = df.copy()
    cleaned.columns = [str(c).strip().lower().replace(" ", "_") for c in cleaned.columns]
    cleaned = cleaned.rename(columns={k: v for k, v in COLUMN_ALIASES.items() if k in cleaned.columns})

    missing = REQUIRED_COLUMNS - set(cleaned.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")

    cleaned["loan_id"] = cleaned["loan_id"].astype(str).str.strip()
    cleaned["dpd"] = _num_col(cleaned, "dpd", 0.0).astype(int)
    cleaned["outstanding_principal"] = _num_col(cleaned, "outstanding_principal", 0.0)

    if (cleaned["dpd"] < 0).any() or (cleaned["outstanding_principal"] < 0).any():
        raise ValueError("Negative DPD or negative outstanding_principal detected (failed UAT-001 gate).")

    cleaned["overdue_amount"] = _num_col(cleaned, "overdue_amount", 0.0)
    cleaned["bounce_count_60d"] = _num_col(cleaned, "bounce_count_60d", 0.0).astype(int)
    cleaned["partial_count_90d"] = _num_col(cleaned, "partial_count_90d", 0.0).astype(int)
    cleaned["product_code"] = _str_col(cleaned, "product_code", "PL_STD")
    cleaned["region"] = _str_col(cleaned, "region", "West")
    cleaned["account_status"] = _str_col(cleaned, "account_status", "ACTIVE").str.upper()

    cleaned["dpd_bucket"] = cleaned["dpd"].apply(assign_dpd_bucket)

    ews_tags: list[str] = []
    for row in cleaned.itertuples():
        triggers: list[str] = []
        if int(row.bounce_count_60d) >= 2:
            triggers.append("EWS-001: Multi-Bounce")
        if int(row.partial_count_90d) >= 2:
            triggers.append("EWS-002: Partial-Pay Stress")
        if 1 <= int(row.dpd) <= 29:
            triggers.append("EWS-003: Early SMA-0 Slippage")
        if int(row.dpd) == 0 and float(row.overdue_amount) > 0:
            triggers.append("EWS-008: DQ Hold (DPD=0 w/ Overdue)")
        ews_tags.append(", ".join(triggers) if triggers else "None")
    cleaned["triggered_ews"] = ews_tags

    eligible_mask = cleaned["account_status"].isin(["ACTIVE", "RESTRUCTURED"]) & (cleaned["dpd"] < 30)
    raw_logit = (
        -2.9
        + 0.13 * cleaned["dpd"].astype(float)
        + 0.55 * cleaned["bounce_count_60d"].astype(float)
        + 0.35 * cleaned["partial_count_90d"].astype(float)
    )
    probs = np.round(1.0 / (1.0 + np.exp(-raw_logit)), 4)

    cleaned["risk_probability"] = np.where(eligible_mask, probs, np.nan)
    cleaned["risk_band"] = np.where(
        ~eligible_mask,
        "Not Scored",
        np.where(probs >= 0.45, "Very High", np.where(probs >= 0.25, "High", np.where(probs >= 0.10, "Medium", "Low"))),
    )
    return cleaned