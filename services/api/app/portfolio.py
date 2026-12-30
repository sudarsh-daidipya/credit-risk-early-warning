"""Portfolio analytics engine reusing CR-EWIS synthetic CSVs and app.csv_analyzer."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from app.csv_analyzer import prepare_uploaded_portfolio
from services.api.app.config import SYNTHETIC_DATA_DIR

BRANCH_REGION_MAP = {
    "BR_MUM_01": "West",
    "BR_PUN_01": "West",
    "BR_AMD_01": "West",
    "BR_DEL_01": "North",
    "BR_LKO_01": "North",
    "BR_BLR_01": "South",
    "BR_CHN_01": "South",
    "BR_PAT_01": "East",
    "BR_KOL_01": "East",
    "BR_BPL_01": "Central",
}


def _fallback_demo_df() -> pd.DataFrame:
    """Small deterministic synthetic portfolio if CSV files are unavailable."""
    rows = [
        ("LN_DEMO_001", "PL_STD", "West", 0, 420000.0, 0.0, 0, 12, 42.0, False),
        ("LN_DEMO_002", "SBL_WC", "North", 18, 860000.0, 43000.0, 2, 30, 88.0, False),
        ("LN_DEMO_003", "CD_INS", "South", 42, 165000.0, 24000.0, 1, 20, 68.0, False),
        ("LN_DEMO_004", "SBL_WC", "East", 74, 590000.0, 88000.0, 3, 45, 92.0, False),
        ("LN_DEMO_005", "PL_STD", "Central", 104, 310000.0, 120000.0, 4, 60, 96.0, True),
        ("LN_DEMO_006", "PL_STD", "West", 0, 250000.0, 0.0, 0, 0, 35.0, False),
    ]
    raw = pd.DataFrame(
        rows,
        columns=[
            "loan_id",
            "product_code",
            "region",
            "dpd",
            "outstanding_principal",
            "overdue_amount",
            "bounce_count_60d",
            "bureau_score_drop",
            "utilization_pct",
            "restructured_flag",
        ],
    )
    return prepare_uploaded_portfolio(raw)


@lru_cache(maxsize=1)
def load_synthetic_portfolio() -> tuple[pd.DataFrame, str, str]:
    """Load latest snapshot from data/synthetic CSVs and run through app.csv_analyzer."""
    snaps_path = SYNTHETIC_DATA_DIR / "loan_snapshots.csv"
    loans_path = SYNTHETIC_DATA_DIR / "loans.csv"
    payments_path = SYNTHETIC_DATA_DIR / "payments.csv"

    if not snaps_path.exists() or not loans_path.exists():
        return _fallback_demo_df(), "SYNTHETIC_FALLBACK", "2026-12-18"

    snaps = pd.read_csv(snaps_path)
    as_of = str(snaps["snapshot_date"].max())
    latest = snaps[snaps["snapshot_date"] == as_of].copy()
    latest = latest[latest["account_status"].isin(["ACTIVE", "RESTRUCTURED"])].copy()
    if latest.empty:
        latest = snaps[snaps["snapshot_date"] == as_of].copy()

    loans = pd.read_csv(loans_path, usecols=["loan_id", "product_code", "branch_code", "sanctioned_amount", "is_restructured"])
    merged = latest.merge(loans, on="loan_id", how="left")
    merged["region"] = merged["branch_code"].map(BRANCH_REGION_MAP).fillna("National")
    merged["restructured_flag"] = merged["is_restructured"].fillna(False)

    # Derive 60-day bounce counts from synthetic payments if available
    if payments_path.exists():
        pay = pd.read_csv(payments_path, usecols=["loan_id", "payment_date", "payment_status"])
        cutoff = pd.to_datetime(as_of) - pd.Timedelta(days=60)
        p_dt = pd.to_datetime(pay["payment_date"], errors="coerce")
        bounces = (
            pay[(p_dt >= cutoff) & (p_dt <= pd.to_datetime(as_of)) & (pay["payment_status"].isin(["FAILED", "BOUNCED"]))]
            .groupby("loan_id")
            .size()
        )
        merged["bounce_count_60d"] = merged["loan_id"].map(bounces).fillna(0).astype(int)
    else:
        merged["bounce_count_60d"] = 0

    sanct = pd.to_numeric(merged["sanctioned_amount"], errors="coerce").replace(0, np.nan)
    merged["utilization_pct"] = (
        (pd.to_numeric(merged["outstanding_principal"], errors="coerce") / sanct) * 100.0
    ).clip(lower=0.0, upper=100.0).fillna(40.0).round(1)
    merged["bureau_score_drop"] = np.where(merged["bounce_count_60d"] >= 2, 30, 0)

    # Enforce strict non-negative values before passing to UAT-001 validator
    merged["dpd"] = pd.to_numeric(merged["dpd"], errors="coerce").fillna(0).clip(lower=0).astype(int)
    merged["outstanding_principal"] = pd.to_numeric(merged["outstanding_principal"], errors="coerce").fillna(0.0).clip(lower=0.0)
    merged["overdue_amount"] = pd.to_numeric(merged["overdue_amount"], errors="coerce").fillna(0.0).clip(lower=0.0)

    scored = prepare_uploaded_portfolio(merged)
    return scored, "SYNTHETIC_CSV_MART", as_of


def summarize_portfolio(df: pd.DataFrame, as_of: str, source_label: str, stress_pct: float = 0.0) -> dict[str, Any]:
    """Compute portfolio KPIs, DPD buckets, region/product breakdown, and PD summary."""
    work = df.copy()
    stress_factor = 1.0 + max(-50.0, min(200.0, float(stress_pct))) / 100.0
    if stress_pct != 0.0:
        elig = work["risk_probability"].notna()
        work.loc[elig, "risk_probability"] = (work.loc[elig, "risk_probability"] * stress_factor).clip(0.0, 0.9999)

    total_loans = int(len(work))
    tot_pos = float(work["outstanding_principal"].sum())
    tot_ovd = float(work["overdue_amount"].sum())
    par1_pos = float(work.loc[work["dpd"] >= 1, "outstanding_principal"].sum())
    par30_pos = float(work.loc[work["dpd"] >= 30, "outstanding_principal"].sum())
    par90_pos = float(work.loc[work["dpd"] >= 90, "outstanding_principal"].sum())

    lgd = 0.45
    pd_series = work["risk_probability"].fillna(0.0)
    expected_loss = float((work["outstanding_principal"] * pd_series * lgd).sum())
    eligible_count = int(work["risk_probability"].notna().sum())
    avg_pd = float(work.loc[work["risk_probability"].notna(), "risk_probability"].mean()) if eligible_count else 0.0

    ews_rows = work[work["triggered_ews"] != "None"]
    ews_count = int(len(ews_rows))
    ews_exposure = float(ews_rows["outstanding_principal"].sum())

    bucket_order = [
        "0 DPD (Current)",
        "1-30 DPD (SMA-0)",
        "31-60 DPD (SMA-1)",
        "61-89 DPD (SMA-2)",
        "90+ DPD (NPA)",
    ]
    buckets = []
    for b in bucket_order:
        sub = work[work["dpd_bucket"] == b]
        buckets.append(
            {
                "bucket": b,
                "accounts": int(len(sub)),
                "outstanding_principal": round(float(sub["outstanding_principal"].sum()), 2),
                "overdue_amount": round(float(sub["overdue_amount"].sum()), 2),
            }
        )

    by_product = []
    for prod, grp in work.groupby("product_code"):
        p_pos = float(grp["outstanding_principal"].sum())
        p_par30 = float(grp.loc[grp["dpd"] >= 30, "outstanding_principal"].sum())
        by_product.append(
            {
                "product_code": str(prod),
                "accounts": int(len(grp)),
                "outstanding_principal": round(p_pos, 2),
                "par_30_pct": round((100.0 * p_par30 / p_pos) if p_pos > 0 else 0.0, 2),
            }
        )

    by_region = []
    for reg, grp in work.groupby("region"):
        r_pos = float(grp["outstanding_principal"].sum())
        r_par30 = float(grp.loc[grp["dpd"] >= 30, "outstanding_principal"].sum())
        by_region.append(
            {
                "region": str(reg),
                "accounts": int(len(grp)),
                "outstanding_principal": round(r_pos, 2),
                "par_30_pct": round((100.0 * r_par30 / r_pos) if r_pos > 0 else 0.0, 2),
            }
        )

    band_order = ["Low Risk", "Moderate Risk", "High Risk", "Critical Risk", "Not Scored"]
    risk_bands = []
    for band in band_order:
        sub = work[work["risk_band"] == band]
        risk_bands.append(
            {
                "risk_band": band,
                "accounts": int(len(sub)),
                "outstanding_principal": round(float(sub["outstanding_principal"].sum()), 2),
            }
        )

    return {
        "as_of_date": as_of,
        "source": source_label,
        "synthetic_only": source_label.startswith("SYNTHETIC"),
        "stress_shock_pct": round(float(stress_pct), 1),
        "kpis": {
            "total_loans": total_loans,
            "outstanding_principal": round(tot_pos, 2),
            "overdue_amount": round(tot_ovd, 2),
            "par_1_pct": round((100.0 * par1_pos / tot_pos) if tot_pos > 0 else 0.0, 2),
            "par_30_pct": round((100.0 * par30_pos / tot_pos) if tot_pos > 0 else 0.0, 2),
            "par_90_pct": round((100.0 * par90_pos / tot_pos) if tot_pos > 0 else 0.0, 2),
            "expected_loss_45lgd": round(expected_loss, 2),
            "eligible_pd_accounts": eligible_count,
            "avg_pd_pct": round(avg_pd * 100.0, 2),
            "ews_alert_count": ews_count,
            "ews_exposed_principal": round(ews_exposure, 2),
        },
        "dpd_buckets": buckets,
        "by_product": sorted(by_product, key=lambda x: x["outstanding_principal"], reverse=True),
        "by_region": sorted(by_region, key=lambda x: x["outstanding_principal"], reverse=True),
        "risk_bands": risk_bands,
    }


def extract_ews_alerts(df: pd.DataFrame, disposition_map: dict[str, dict[str, str]] | None = None, limit: int = 120) -> list[dict[str, Any]]:
    """Return structured EWS alerts with optional persisted disposition overrides."""
    disp = disposition_map or {}
    flagged = df[df["triggered_ews"] != "None"].copy()
    flagged = flagged.sort_values(by=["dpd", "outstanding_principal"], ascending=[False, False]).head(limit)

    alerts: list[dict[str, Any]] = []
    for _, row in flagged.iterrows():
        tag = str(row["triggered_ews"])
        rule_id = tag.split(":", 1)[0].strip() if ":" in tag else "EWS-001"
        summary = tag.split(":", 1)[1].strip() if ":" in tag else tag
        loan_id = str(row["loan_id"])
        alert_id = f"ALT_{rule_id}_{loan_id}"
        sev = (
            "DATA-QUALITY-HOLD"
            if rule_id == "EWS-008"
            else ("HIGH" if rule_id in ("EWS-001", "EWS-004", "EWS-005") else "MEDIUM")
        )
        ov = disp.get(alert_id, {})
        pd_val = None if pd.isna(row["risk_probability"]) else round(float(row["risk_probability"]), 4)
        alerts.append(
            {
                "alert_id": alert_id,
                "loan_id": loan_id,
                "rule_id": rule_id,
                "severity": sev,
                "summary": summary,
                "product_code": str(row["product_code"]),
                "region": str(row["region"]),
                "dpd": int(row["dpd"]),
                "dpd_bucket": str(row["dpd_bucket"]),
                "outstanding_principal": round(float(row["outstanding_principal"]), 2),
                "overdue_amount": round(float(row["overdue_amount"]), 2),
                "risk_probability": pd_val,
                "risk_band": str(row["risk_band"]),
                "disposition_status": ov.get("new_status", "OPEN"),
                "reviewer": ov.get("reviewer", "Unassigned"),
                "notes": ov.get("notes", ""),
            }
        )
    return alerts
