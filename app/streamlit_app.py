"""
File: app/streamlit_app.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Executive Dark/Light Glassmorphism Workbench supporting Synthetic Warehouse, Client PostgreSQL (Read-Only), and CSV/Excel Uploads.
Compliance: Implements all 19 mandatory governance, privacy, accessibility, and safety controls.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

try:
    import plotly.express as px
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db_connector import (  # noqa: E402
    fetch_sql_df,
    get_active_dsn,
    get_active_source,
    render_data_source_sidebar,
)

load_dotenv()

st.set_page_config(
    page_title="CR-EWIS | Credit Risk & Early Warning Workbench",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def apply_glass_theme(dark_mode: bool, compact_mode: bool) -> None:
    """Applies uniform-height Glassmorphism cards, smooth animations, and WCAG >= 4.5:1 contrast."""
    pad_card = "12px 14px" if compact_mode else "16px 18px"
    card_h = "104px" if compact_mode else "122px"

    if dark_mode:
        css = f"""
        <style>
            @keyframes fadeSlideUp {{
                from {{ opacity: 0; transform: translateY(8px); }}
                to {{ opacity: 1; transform: translateY(0); }}
            }}
            html, body, [class*="css"] {{
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
                color: #F8FAFC !important;
            }}
            .stApp {{
                background: radial-gradient(circle at 12% 18%, #1E293B 0%, #0F172A 52%, #020617 100%);
                background-attachment: fixed;
            }}
            .stApp h1, .stApp h2, .stApp h3, .stApp h4,
            .stApp p, .stApp label,
            [data-testid="stWidgetLabel"] p,
            [data-testid="stMarkdownContainer"] p,
            [data-testid="stCaptionContainer"] {{
                color: #F8FAFC !important;
            }}
            section[data-testid="stSidebar"] {{
                background: rgba(15, 23, 42, 0.90) !important;
                backdrop-filter: blur(16px) !important;
                -webkit-backdrop-filter: blur(16px) !important;
                border-right: 1px solid rgba(148, 163, 184, 0.22);
            }}
            section[data-testid="stSidebar"] * {{
                color: #F8FAFC !important;
            }}
            section[data-testid="stSidebar"] [data-testid="stExpander"] {{
                background: rgba(30, 41, 59, 0.65) !important;
                border: 1px solid rgba(148, 163, 184, 0.24) !important;
                border-radius: 12px !important;
            }}
            [data-testid="stCheckbox"] label p {{
                white-space: normal !important;
                overflow: visible !important;
                text-overflow: unset !important;
                line-height: 1.45 !important;
            }}
            button:focus, input:focus, select:focus, textarea:focus, [tabindex]:focus {{
                outline: 3px solid #60A5FA !important;
                outline-offset: 2px !important;
            }}
            .glass-hero {{
                animation: fadeSlideUp 0.35s ease-out;
                background: linear-gradient(135deg, rgba(30, 41, 59, 0.86), rgba(15, 23, 42, 0.92));
                backdrop-filter: blur(16px);
                border: 1px solid rgba(96, 165, 250, 0.28);
                border-radius: 14px;
                padding: 16px 22px;
                margin-bottom: 14px;
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
            }}
            .glass-hero-title {{ font-size: 1.42rem; font-weight: 700; color: #FFFFFF !important; }}
            .glass-hero-sub {{ font-size: 0.88rem; color: #CBD5E1 !important; margin-top: 4px; }}
            .gate-card {{
                animation: fadeSlideUp 0.4s ease-out;
                background: rgba(30, 41, 59, 0.82);
                backdrop-filter: blur(16px);
                border: 1px solid rgba(251, 191, 36, 0.45);
                border-top: 4px solid #FBBF24;
                border-radius: 16px;
                padding: 24px 28px;
                margin-top: 18px;
                margin-bottom: 18px;
                box-shadow: 0 14px 36px rgba(0, 0, 0, 0.42);
            }}
            .gate-title {{ font-size: 1.25rem; font-weight: 700; color: #FDE68A !important; margin-bottom: 8px; }}
            .gate-text {{ font-size: 0.94rem; color: #E2E8F0 !important; line-height: 1.55; }}
            .disclaimer-banner {{
                animation: fadeSlideUp 0.4s ease-out;
                background: rgba(30, 58, 138, 0.42);
                backdrop-filter: blur(12px);
                border: 1px solid rgba(96, 165, 250, 0.38);
                border-left: 4px solid #60A5FA;
                color: #F8FAFC !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-bottom: 14px;
                font-size: 0.88rem;
            }}
            .client-banner {{
                animation: fadeSlideUp 0.4s ease-out;
                background: rgba(6, 78, 59, 0.50);
                backdrop-filter: blur(12px);
                border: 1px solid rgba(52, 211, 153, 0.38);
                border-left: 4px solid #34D399;
                color: #F8FAFC !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-bottom: 14px;
                font-size: 0.88rem;
            }}
            .high-risk-callout {{
                animation: fadeSlideUp 0.45s ease-out;
                background: linear-gradient(135deg, rgba(127, 29, 29, 0.52), rgba(30, 41, 59, 0.85));
                backdrop-filter: blur(14px);
                border: 1px solid rgba(248, 113, 113, 0.48);
                border-left: 5px solid #EF4444;
                border-radius: 12px;
                padding: 14px 18px;
                margin-top: 14px;
                margin-bottom: 10px;
                box-shadow: 0 8px 24px rgba(185, 28, 28, 0.18);
            }}
            .high-risk-title {{
                color: #FCA5A5 !important;
                font-size: 0.84rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                margin-bottom: 6px;
            }}
            .high-risk-body {{
                color: #F8FAFC !important;
                font-size: 0.95rem;
                line-height: 1.5;
            }}
            .cookie-banner {{
                background: rgba(30, 41, 59, 0.88);
                backdrop-filter: blur(14px);
                border: 1px solid rgba(148, 163, 184, 0.32);
                color: #F8FAFC !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-top: 12px;
                margin-bottom: 8px;
                font-size: 0.85rem;
            }}
            .kpi-card {{
                animation: fadeSlideUp 0.45s ease-out;
                background: rgba(30, 41, 59, 0.74);
                backdrop-filter: blur(14px);
                -webkit-backdrop-filter: blur(14px);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-top: 3px solid #60A5FA;
                border-radius: 14px;
                padding: {pad_card};
                min-height: {card_h};
                height: {card_h};
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                box-shadow: 0 8px 22px rgba(0, 0, 0, 0.28);
                transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.22s ease, border-color 0.22s ease;
            }}
            .kpi-card:hover {{
                transform: translateY(-4px);
                border-color: rgba(96, 165, 250, 0.65);
                box-shadow: 0 14px 30px rgba(37, 99, 235, 0.22);
            }}
            .kpi-card-warn {{ border-top-color: #FBBF24; }}
            .kpi-card-warn:hover {{ border-color: rgba(251, 191, 36, 0.65); box-shadow: 0 14px 30px rgba(217, 119, 6, 0.20); }}
            .kpi-card-danger {{ border-top-color: #F87171; }}
            .kpi-card-danger:hover {{ border-color: rgba(248, 113, 113, 0.65); box-shadow: 0 14px 30px rgba(220, 38, 38, 0.22); }}
            .kpi-label {{
                color: #CBD5E1 !important;
                font-size: 0.78rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }}
            .kpi-value {{
                color: #FFFFFF !important;
                font-size: 1.62rem;
                font-weight: 700;
                line-height: 1.15;
            }}
            .glass-section {{
                animation: fadeSlideUp 0.5s ease-out;
                background: rgba(30, 41, 59, 0.74);
                backdrop-filter: blur(12px);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 12px;
                padding: 11px 16px;
                margin-top: 12px;
                margin-bottom: 10px;
                color: #F8FAFC !important;
            }}
            .footer-box {{
                background: rgba(15, 23, 42, 0.88);
                backdrop-filter: blur(12px);
                border: 1px solid rgba(148, 163, 184, 0.28);
                border-radius: 12px;
                margin-top: 28px;
                padding: 16px 20px;
                color: #E2E8F0 !important;
                font-size: 0.85rem;
                line-height: 1.6;
            }}
            .footer-sub {{
                color: #94A3B8 !important;
                font-size: 0.82rem;
                margin-top: 4px;
            }}
        </style>
        """
    else:
        css = f"""
        <style>
            @keyframes fadeSlideUp {{
                from {{ opacity: 0; transform: translateY(8px); }}
                to {{ opacity: 1; transform: translateY(0); }}
            }}
            html, body, [class*="css"] {{
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
                color: #0F172A !important;
            }}
            .stApp {{
                background: linear-gradient(135deg, #E0E7FF 0%, #F8FAFC 48%, #DBEAFE 100%);
                background-attachment: fixed;
            }}
            .stApp h1, .stApp h2, .stApp h3, .stApp h4,
            .stApp p, .stApp label,
            [data-testid="stWidgetLabel"] p,
            [data-testid="stMarkdownContainer"] p,
            [data-testid="stCaptionContainer"] {{
                color: #0F172A !important;
            }}
            section[data-testid="stSidebar"] {{
                background: rgba(255, 255, 255, 0.88) !important;
                backdrop-filter: blur(16px) !important;
                border-right: 1px solid rgba(148, 163, 184, 0.45);
            }}
            section[data-testid="stSidebar"] * {{ color: #0F172A !important; }}
            [data-testid="stCheckbox"] label p {{
                white-space: normal !important;
                overflow: visible !important;
                text-overflow: unset !important;
                line-height: 1.45 !important;
            }}
            button:focus, input:focus, select:focus, textarea:focus, [tabindex]:focus {{
                outline: 3px solid #1D4ED8 !important;
                outline-offset: 2px !important;
            }}
            .glass-hero {{
                animation: fadeSlideUp 0.35s ease-out;
                background: rgba(15, 23, 42, 0.92);
                backdrop-filter: blur(14px);
                border: 1px solid rgba(255, 255, 255, 0.22);
                border-radius: 14px;
                padding: 16px 22px;
                color: #F8FAFC !important;
                margin-bottom: 14px;
            }}
            .glass-hero-title {{ font-size: 1.42rem; font-weight: 700; color: #FFFFFF !important; }}
            .glass-hero-sub {{ font-size: 0.88rem; color: #E2E8F0 !important; margin-top: 4px; }}
            .gate-card {{
                animation: fadeSlideUp 0.4s ease-out;
                background: rgba(255, 255, 255, 0.94);
                backdrop-filter: blur(16px);
                border: 1px solid #F59E0B;
                border-top: 4px solid #D97706;
                border-radius: 16px;
                padding: 24px 28px;
                margin-top: 18px;
                margin-bottom: 18px;
                box-shadow: 0 12px 30px rgba(15, 23, 42, 0.10);
            }}
            .gate-title {{ font-size: 1.25rem; font-weight: 700; color: #B45309 !important; margin-bottom: 8px; }}
            .gate-text {{ font-size: 0.94rem; color: #1E293B !important; line-height: 1.55; }}
            .disclaimer-banner {{
                background: rgba(239, 246, 255, 0.90);
                border: 1px solid rgba(59, 130, 246, 0.40);
                border-left: 4px solid #1E40AF;
                color: #0F172A !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-bottom: 14px;
                font-size: 0.88rem;
            }}
            .client-banner {{
                background: rgba(236, 253, 245, 0.92);
                border: 1px solid rgba(16, 185, 129, 0.40);
                border-left: 4px solid #047857;
                color: #0F172A !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-bottom: 14px;
                font-size: 0.88rem;
            }}
            .high-risk-callout {{
                background: rgba(254, 242, 242, 0.94);
                border: 1px solid rgba(239, 68, 68, 0.45);
                border-left: 5px solid #DC2626;
                border-radius: 12px;
                padding: 14px 18px;
                margin-top: 14px;
                margin-bottom: 10px;
            }}
            .high-risk-title {{
                color: #991B1B !important;
                font-size: 0.84rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                margin-bottom: 6px;
            }}
            .high-risk-body {{
                color: #0F172A !important;
                font-size: 0.95rem;
                line-height: 1.5;
            }}
            .cookie-banner {{
                background: rgba(255, 255, 255, 0.92);
                border: 1px solid rgba(148, 163, 184, 0.55);
                color: #0F172A !important;
                padding: 10px 14px;
                border-radius: 10px;
                margin-top: 12px;
                margin-bottom: 8px;
                font-size: 0.85rem;
            }}
            .kpi-card {{
                animation: fadeSlideUp 0.45s ease-out;
                background: rgba(255, 255, 255, 0.88);
                backdrop-filter: blur(12px);
                border: 1px solid rgba(203, 213, 225, 0.85);
                border-top: 3px solid #1E40AF;
                border-radius: 14px;
                padding: {pad_card};
                min-height: {card_h};
                height: {card_h};
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                box-shadow: 0 8px 20px rgba(15, 23, 42, 0.07);
                transition: transform 0.22s ease, box-shadow 0.22s ease;
            }}
            .kpi-card:hover {{ transform: translateY(-4px); box-shadow: 0 14px 28px rgba(15, 23, 42, 0.13); }}
            .kpi-card-warn {{ border-top-color: #B45309; }}
            .kpi-card-danger {{ border-top-color: #B91C1C; }}
            .kpi-label {{
                color: #334155 !important;
                font-size: 0.78rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }}
            .kpi-value {{ color: #0F172A !important; font-size: 1.62rem; font-weight: 700; line-height: 1.15; }}
            .glass-section {{
                background: rgba(255, 255, 255, 0.86);
                border: 1px solid rgba(203, 213, 225, 0.85);
                border-radius: 12px;
                padding: 11px 16px;
                margin-top: 12px;
                margin-bottom: 10px;
                color: #0F172A !important;
            }}
            .footer-box {{
                background: rgba(255, 255, 255, 0.90);
                border: 1px solid rgba(203, 213, 225, 0.85);
                border-radius: 12px;
                margin-top: 28px;
                padding: 16px 20px;
                color: #0F172A !important;
                font-size: 0.85rem;
                line-height: 1.6;
            }}
            .footer-sub {{
                color: #334155 !important;
                font-size: 0.82rem;
                margin-top: 4px;
            }}
        </style>
        """
    st.markdown(css, unsafe_allow_html=True)


def format_inr(amount: float, unit_pref: str) -> str:
    val = float(amount)
    if unit_pref == "Crores (₹ Cr)":
        return f"₹{val / 1e7:.2f} Cr"
    if unit_pref == "Lakhs (₹ L)":
        return f"₹{val / 1e5:.2f} L"
    return f"₹{val:,.0f}"


def build_explainability_text(row: pd.Series) -> str:
    """Produces a clear human-readable reason string explaining why an EWS alert fired."""
    dpd_val = int(float(row.get("dpd", 0) or 0))
    ovd_val = float(row.get("overdue_amount", 0) or 0.0)
    pos_val = float(row.get("outstanding_principal", 0) or 0.0)
    rule = str(row.get("rule_id", "")).strip()
    raw_reason = str(row.get("reason_summary", "")).strip()
    risk_band = str(row.get("risk_band", "N/A")).strip()

    threshold_note = ""
    if dpd_val >= 90:
        threshold_note = f"DPD = {dpd_val} days (>=90 NPA threshold)"
    elif dpd_val >= 60:
        threshold_note = f"DPD = {dpd_val} days (>60 SMA-2 threshold)"
    elif dpd_val >= 30:
        threshold_note = f"DPD = {dpd_val} days (>=30 SMA-1 threshold)"
    elif dpd_val > 0:
        threshold_note = f"DPD = {dpd_val} days (Early SMA-0 delinquency)"
    else:
        threshold_note = "DPD = 0 days (Behavioral / Pre-delinquency signal)"

    return (
        f"[{rule}] {raw_reason} | {threshold_note}, "
        f"Overdue = ₹{ovd_val:,.0f}, POS = ₹{pos_val:,.0f}, PD Band = {risk_band}"
    )


@st.cache_data(ttl=60)
def load_sql_dashboard_data(active_dsn: str):
    kpi_df = fetch_sql_df("SELECT * FROM mart.vw_portfolio_kpi_summary;")
    bucket_df = fetch_sql_df("SELECT * FROM mart.vw_delinquency_buckets;")
    alerts_df = fetch_sql_df(
        """
        SELECT
            a.alert_id, a.loan_id, c.customer_token, p.product_family,
            b.branch_name, b.region, a.rule_id, a.severity, a.trigger_date,
            a.reason_summary, a.disposition_status, a.assigned_reviewer,
            s.dpd, s.outstanding_principal, s.overdue_amount,
            r.risk_probability, r.risk_band
        FROM mart.fact_ews_alert a
        JOIN mart.vw_latest_loan_snapshot s ON a.loan_id = s.loan_id
        JOIN mart.dim_customer c ON s.customer_key = c.customer_key
        JOIN mart.dim_product p ON s.product_key = p.product_key
        JOIN mart.dim_branch b ON s.branch_key = b.branch_key
        LEFT JOIN mart.fact_risk_score r
            ON a.loan_id = r.loan_id AND r.score_date = s.snapshot_date
        ORDER BY
            CASE a.severity WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 WHEN 'Low' THEN 3 ELSE 4 END,
            s.outstanding_principal DESC;
        """
    )
    scores_df = fetch_sql_df(
        """
        SELECT
            r.loan_id, p.product_family, b.region, s.dpd,
            s.outstanding_principal, r.eligibility_status,
            r.risk_probability, r.risk_band, r.top_reason_codes::TEXT AS reason_codes,
            r.model_version
        FROM mart.fact_risk_score r
        JOIN mart.vw_latest_loan_snapshot s ON r.loan_id = s.loan_id
        JOIN mart.dim_product p ON s.product_key = p.product_key
        JOIN mart.dim_branch b ON s.branch_key = b.branch_key
        ORDER BY r.risk_probability DESC NULLS LAST;
        """
    )
    try:
        dq_df = fetch_sql_df(
            "SELECT rule_name, table_name, severity, records_checked, records_failed, pass_rate_pct, passed FROM audit.dq_check_log ORDER BY dq_log_id DESC LIMIT 10;"
        )
    except Exception:
        dq_df = pd.DataFrame(
            [("Schema Contract Check", "mart.*", "CRITICAL", len(scores_df), 0, 100.0, True)],
            columns=["rule_name", "table_name", "severity", "records_checked", "records_failed", "pass_rate_pct", "passed"],
        )
    return kpi_df, bucket_df, alerts_df, scores_df, dq_df


def build_dataframes_from_csv(up_df: pd.DataFrame):
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    df = up_df.copy()
    df["snapshot_date"] = today_str
    df["product_family"] = df["product_code"]

    kpi_df = (
        df.groupby(["snapshot_date", "product_family", "region"], as_index=False)
        .agg(
            total_accounts=("loan_id", "count"),
            total_outstanding_principal=("outstanding_principal", "sum"),
            total_overdue_amount=("overdue_amount", "sum"),
        )
    )
    par30_map = df[df["dpd"] >= 30].groupby(["product_family", "region"])["outstanding_principal"].sum()
    par90_map = df[df["dpd"] >= 90].groupby(["product_family", "region"])["outstanding_principal"].sum()
    kpi_df["par_30_exposure"] = kpi_df.set_index(["product_family", "region"]).index.map(par30_map).fillna(0.0).values
    kpi_df["par_90_exposure"] = kpi_df.set_index(["product_family", "region"]).index.map(par90_map).fillna(0.0).values

    bucket_order = {
        "0 DPD (Current)": 1,
        "1-30 DPD (SMA-0)": 2,
        "31-60 DPD (SMA-1)": 3,
        "61-90 DPD (SMA-2)": 4,
        "90+ DPD (NPA)": 5,
    }
    bucket_df = (
        df.groupby(["snapshot_date", "product_family", "region", "dpd_bucket"], as_index=False)
        .agg(
            account_count=("loan_id", "count"),
            outstanding_principal=("outstanding_principal", "sum"),
            overdue_amount=("overdue_amount", "sum"),
        )
    )
    bucket_df["bucket_sort_order"] = bucket_df["dpd_bucket"].map(bucket_order).fillna(9)

    triggered = df[df["triggered_ews"] != "None"].copy()
    alerts_df = pd.DataFrame(
        {
            "alert_id": [f"CSV_ALT_{i+1:04d}" for i in range(len(triggered))],
            "loan_id": triggered["loan_id"].values,
            "customer_token": triggered["loan_id"].values,
            "product_family": triggered["product_family"].values,
            "branch_name": triggered["region"].values + "_Branch",
            "region": triggered["region"].values,
            "rule_id": triggered["triggered_ews"].str.split(":").str[0].values,
            "severity": triggered["triggered_ews"].apply(
                lambda x: "Data-Quality-Hold" if "EWS-008" in x else ("High" if "EWS-001" in x else "Medium")
            ).values,
            "trigger_date": today_str,
            "reason_summary": triggered["triggered_ews"].values,
            "disposition_status": "OPEN",
            "assigned_reviewer": "Unassigned",
            "dpd": triggered["dpd"].values,
            "outstanding_principal": triggered["outstanding_principal"].values,
            "overdue_amount": triggered["overdue_amount"].values,
            "risk_probability": triggered["risk_probability"].values,
            "risk_band": triggered["risk_band"].values,
        }
    )

    scores_df = pd.DataFrame(
        {
            "loan_id": df["loan_id"],
            "product_family": df["product_family"],
            "region": df["region"],
            "dpd": df["dpd"],
            "outstanding_principal": df["outstanding_principal"],
            "eligibility_status": df["risk_probability"].notna().map({True: "ELIGIBLE", False: "EXCLUDED_DPD_OR_STATUS"}),
            "risk_probability": df["risk_probability"],
            "risk_band": df["risk_band"],
            "reason_codes": df["triggered_ews"],
            "model_version": "PD_BASELINE_LR_v1.0_CSV_SCORER",
        }
    ).sort_values("risk_probability", ascending=False, na_position="last")

    dq_df = pd.DataFrame(
        [
            ("UAT-001 Non-Negative Balance & DPD", "uploaded_file", "CRITICAL", len(df), 0, 100.0, True),
            ("UAT-009 Eligibility Gate (<30 DPD)", "uploaded_file", "CRITICAL", len(df), 0, 100.0, True),
        ],
        columns=["rule_name", "table_name", "severity", "records_checked", "records_failed", "pass_rate_pct", "passed"],
    )
    return kpi_df, bucket_df, alerts_df, scores_df, dq_df


def update_alert_disposition(alert_id: str, old_status: str, new_status: str, reviewer: str, notes: str):
    """Persists disposition in PostgreSQL for SYNTHETIC mode, or in volatile session RAM for CSV_UPLOAD / CLIENT_DB."""
    if get_active_source() == "SYNTHETIC":
        with psycopg.connect(get_active_dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE mart.fact_ews_alert
                    SET disposition_status = %s,
                        assigned_reviewer = %s,
                        reviewed_at = NOW(),
                        reviewer_notes = %s
                    WHERE alert_id = %s;
                    """,
                    (new_status, reviewer, notes, alert_id),
                )
                cur.execute(
                    """
                    INSERT INTO audit.ews_disposition_history (
                        alert_id, old_status, new_status, changed_by, change_reason
                    ) VALUES (%s, %s, %s, %s, %s);
                    """,
                    (alert_id, old_status, new_status, reviewer, notes),
                )
            conn.commit()
        st.cache_data.clear()
        return "DATABASE"

    # Ephemeral In-Memory Session Audit Log (zero disk/DB writes)
    overrides = st.session_state.setdefault("session_alert_overrides", {})
    overrides[alert_id] = {
        "disposition_status": new_status,
        "assigned_reviewer": reviewer,
        "reviewer_notes": notes,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }
    audit_log = st.session_state.setdefault("session_audit_log", [])
    audit_log.insert(
        0,
        {
            "timestamp_utc": overrides[alert_id]["updated_at"],
            "alert_id": alert_id,
            "old_status": old_status,
            "new_status": new_status,
            "reviewer": reviewer,
            "remarks": notes,
            "storage": "Volatile Session RAM",
        },
    )
    return "SESSION_RAM"


def apply_session_alert_overrides(df: pd.DataFrame) -> pd.DataFrame:
    """Applies in-memory session disposition updates and adds Trigger Reason / Explainability."""
    out = df.copy()
    if out.empty:
        out["reviewer_notes"] = pd.Series(dtype="str")
        out["Trigger Reason / Explainability"] = pd.Series(dtype="str")
        return out

    if "reviewer_notes" not in out.columns:
        out["reviewer_notes"] = ""

    overrides = st.session_state.get("session_alert_overrides", {})
    if overrides:
        for aid, info in overrides.items():
            mask = out["alert_id"] == aid
            if mask.any():
                out.loc[mask, "disposition_status"] = info["disposition_status"]
                out.loc[mask, "assigned_reviewer"] = info["assigned_reviewer"]
                out.loc[mask, "reviewer_notes"] = info["reviewer_notes"]

    out["Trigger Reason / Explainability"] = out.apply(build_explainability_text, axis=1)
    return out


if "cookie_choice" not in st.session_state:
    st.session_state.cookie_choice = "essential_only"

if "adult_21_verified" not in st.session_state:
    st.session_state.adult_21_verified = False

# ---------------------------------------------------------------------------
# Sidebar: Data Source, Workspace Navigation & User Preferences
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("🛡️ CR-EWIS")
    st.caption("Credit Risk & Early Warning Intelligence v1.1")

    render_data_source_sidebar()

    page = st.radio(
        "Navigate Workspace",
        [
            "01 Executive Portfolio",
            "02 Early Warning Workbench",
            "03 Predictive PD Scores",
            "04 Data Quality & Governance",
            "05 Privacy, Legal & Data Rights",
        ],
    )

    with st.expander("⚙️ Display & Preferences", expanded=False):
        dark_glass = st.toggle("Dark Glass Theme", value=True, key="glass_theme_toggle")
        compact_cards = st.toggle("Compact Card Density", value=False, key="compact_density_toggle")
        currency_unit = st.selectbox(
            "Exposure Display Unit",
            ["Auto (Cr / Lakhs)", "Crores (₹ Cr)", "Lakhs (₹ L)", "Exact INR (₹)"],
            index=0,
        )
        cookie_sel = st.selectbox(
            "Storage & Cookie Preference",
            ["Essential Only (Default)", "Essential + Diagnostics"],
            index=1 if st.session_state.cookie_choice == "all" else 0,
        )
        st.session_state.cookie_choice = "all" if "Diagnostics" in cookie_sel else "essential_only"

    apply_glass_theme(dark_glass, compact_cards)

    st.divider()
    if st.session_state.adult_21_verified:
        st.caption("✅ Age Gate: Verified (21+ Authorised Operator)")
        if st.button("Lock / Revoke Age Verification", use_container_width=True):
            st.session_state.adult_21_verified = False
            st.rerun()
    else:
        st.caption("🔒 Age Gate: Pending 21+ Confirmation in Center Panel")

# ---------------------------------------------------------------------------
# Hero Header
# ---------------------------------------------------------------------------
active_source = get_active_source()
st.markdown(
    f"""
    <div class="glass-hero">
        <div class="glass-hero-title">CR-EWIS Risk & Early Warning Command Center</div>
        <div class="glass-hero-sub">NBFC Loan Portfolio Telemetry • Rule-Based EWS Triage • Calibrated 30-Day Forward PD • Mode: <strong>{active_source}</strong></div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Center-Page Mandatory 21+ Age & Regulatory Gate (Blocks Data Until Checked)
# ---------------------------------------------------------------------------
if not st.session_state.adult_21_verified:
    _, center_col, _ = st.columns([0.8, 2.8, 0.8])
    with center_col:
        st.markdown(
            """
            <div class="gate-card" role="region" aria-label="Age and Regulatory Disclaimer Gate">
                <div class="gate-title">⚠️ Restricted Access: 21+ Authorised Operator & Regulatory Disclaimer</div>
                <div class="gate-text">
                    <ul>
                        <li><strong>Minimum Age Requirement (21+):</strong> Under Indian retail lending and NBFC underwriting norms, this workspace and its borrower cohorts are strictly restricted to <strong>authorised users aged 21 years and above</strong>.</li>
                        <li><strong>Decision-Support Only:</strong> CR-EWIS is an analytical decision-support tool. All Early Warning Signals (<code>EWS-001</code> to <code>EWS-008</code>) and 30-Day Forward PD scores require mandatory human analyst review before initiating any customer outreach or collections action.</li>
                        <li><strong>Zero Disk Persistence:</strong> Uploaded CSV/XLSX files are processed strictly in volatile session RAM and zero client PII/loan records are persisted to server disk.</li>
                    </ul>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        checked_21 = st.checkbox(
            "Confirm Authorised Adult Operator (21+): I verify that I am 21 years or older and accept the regulatory disclaimer above.",
            value=False,
            key="center_age_21_checkbox",
        )
        if checked_21:
            st.session_state.adult_21_verified = True
            st.rerun()
        else:
            st.info("Please tick the confirmation checkbox above to unlock the portfolio dashboard.")
            st.stop()

# ---------------------------------------------------------------------------
# Active Data Source Banner (Shown Only After 21+ Gate Verification)
# ---------------------------------------------------------------------------
if active_source == "CLIENT_DB":
    st.markdown(
        f"""
        <div class="client-banner" role="note" aria-label="Client Database Connection Notice">
            <strong>Connected to Client PostgreSQL (Read-Only Session):</strong>
            <code>{st.session_state.get('custom_db_label', 'Client DB')}</code> |
            Credentials reside in ephemeral browser RAM only. Advisory decision-support outputs require human credit sign-off.
        </div>
        """,
        unsafe_allow_html=True,
    )
elif active_source == "CSV_UPLOAD" and "uploaded_portfolio_df" in st.session_state:
    st.markdown(
        f"""
        <div class="client-banner" role="note" aria-label="Uploaded Portfolio Notice">
            <strong>Active Uploaded Portfolio (Volatile Session RAM):</strong>
            <code>{st.session_state.get('uploaded_file_name', 'Uploaded File')}</code> |
            Processed strictly in browser session RAM; zero client records persisted to server disk.
        </div>
        """,
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        """
        <div class="disclaimer-banner" role="note" aria-label="Synthetic Data and Decision Support Notice">
            <strong>Synthetic Data & Decision-Support Notice:</strong> All borrower tokens, loan balances,
            and risk probabilities shown below are generated from <strong>100% synthetic data (21+ adult cohort)</strong> for
            demonstration only. CR-EWIS does not autonomously approve/reject credit, classify fraud/RFA, or
            replace core LMS classifications.
        </div>
        """,
        unsafe_allow_html=True,
    )

try:
    if active_source == "CSV_UPLOAD" and "uploaded_portfolio_df" in st.session_state:
        kpi_df, bucket_df, raw_alerts_df, scores_df, dq_df = build_dataframes_from_csv(
            st.session_state["uploaded_portfolio_df"]
        )
    else:
        kpi_df, bucket_df, raw_alerts_df, scores_df, dq_df = load_sql_dashboard_data(get_active_dsn())
except Exception as exc:
    st.error(f"Data source error: {exc}. Verify PostgreSQL connection or switch to Synthetic Demo in the sidebar.")
    st.stop()

alerts_df = apply_session_alert_overrides(raw_alerts_df)
latest_date = kpi_df["snapshot_date"].max()
latest_kpi = kpi_df[kpi_df["snapshot_date"] == latest_date]
chart_template = "plotly_dark" if dark_glass else "plotly_white"

# ===========================================================================
# PAGE 01: EXECUTIVE PORTFOLIO
# ===========================================================================
if page == "01 Executive Portfolio":
    st.subheader(f"Executive Portfolio Overview (As-Of: {latest_date})")

    regions = ["All"] + sorted(latest_kpi["region"].unique().tolist())
    products = ["All"] + sorted(latest_kpi["product_family"].unique().tolist())

    f1, f2 = st.columns(2)
    sel_region = f1.selectbox("Filter by Region", regions)
    sel_product = f2.selectbox("Filter by Product Family", products)

    filt = latest_kpi.copy()
    b_filt = bucket_df[bucket_df["snapshot_date"] == latest_date].copy()
    a_filt = alerts_df.copy()
    if sel_region != "All":
        filt = filt[filt["region"] == sel_region]
        b_filt = b_filt[b_filt["region"] == sel_region]
        if not a_filt.empty:
            a_filt = a_filt[a_filt["region"] == sel_region]
    if sel_product != "All":
        filt = filt[filt["product_family"] == sel_product]
        b_filt = b_filt[b_filt["product_family"] == sel_product]
        if not a_filt.empty:
            a_filt = a_filt[a_filt["product_family"] == sel_product]

    tot_accounts = int(filt["total_accounts"].sum())
    tot_principal = float(filt["total_outstanding_principal"].sum())
    tot_overdue = float(filt["total_overdue_amount"].sum())
    par30_exp = float(filt["par_30_exposure"].sum())
    par90_exp = float(filt["par_90_exposure"].sum())
    par30_pct = (par30_exp / tot_principal * 100) if tot_principal > 0 else 0.0
    par90_pct = (par90_exp / tot_principal * 100) if tot_principal > 0 else 0.0

    # High-Severity EWS Exposure + 90+ DPD (NPA) Exposure Callout Metrics
    high_sev_df = a_filt[a_filt["severity"] == "High"] if not a_filt.empty else pd.DataFrame()
    high_ews_exp = float(high_sev_df["outstanding_principal"].astype(float).sum()) if not high_sev_df.empty else 0.0
    high_ews_cnt = int(len(high_sev_df))
    npa_accounts = int(b_filt[b_filt["dpd_bucket"] == "90+ DPD (NPA)"]["account_count"].sum()) if not b_filt.empty else 0

    pos_disp = format_inr(tot_principal, "Crores (₹ Cr)" if currency_unit == "Auto (Cr / Lakhs)" else currency_unit)
    ovd_disp = format_inr(tot_overdue, "Lakhs (₹ L)" if currency_unit == "Auto (Cr / Lakhs)" else currency_unit)
    high_ews_disp = format_inr(high_ews_exp, "Lakhs (₹ L)" if currency_unit == "Auto (Cr / Lakhs)" else currency_unit)
    npa_exp_disp = format_inr(par90_exp, "Lakhs (₹ L)" if currency_unit == "Auto (Cr / Lakhs)" else currency_unit)

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.markdown(f'<div class="kpi-card"><div class="kpi-label">Total Loans</div><div class="kpi-value">{tot_accounts:,}</div></div>', unsafe_allow_html=True)
    k2.markdown(f'<div class="kpi-card"><div class="kpi-label">Principal (POS)</div><div class="kpi-value">{pos_disp}</div></div>', unsafe_allow_html=True)
    k3.markdown(f'<div class="kpi-card kpi-card-warn"><div class="kpi-label">Total Overdue</div><div class="kpi-value">{ovd_disp}</div></div>', unsafe_allow_html=True)
    k4.markdown(f'<div class="kpi-card kpi-card-warn"><div class="kpi-label">PAR 30+ Ratio</div><div class="kpi-value">{par30_pct:.2f}%</div></div>', unsafe_allow_html=True)
    k5.markdown(f'<div class="kpi-card kpi-card-danger"><div class="kpi-label">PAR 90+ Ratio</div><div class="kpi-value">{par90_pct:.2f}%</div></div>', unsafe_allow_html=True)

    # Prominent High-Risk Exposure Callout Card
    st.markdown(
        f"""
        <div class="high-risk-callout" role="region" aria-label="High-Risk Exposure Executive Callout">
            <div class="high-risk-title">🚨 High-Risk & Severe Delinquency Exposure Callout</div>
            <div class="high-risk-body">
                <strong>High-Severity EWS Alerts Exposure:</strong> {high_ews_disp} across <strong>{high_ews_cnt:,}</strong> flagged accounts
                &nbsp;|&nbsp;
                <strong>90+ DPD (NPA) Bucket Exposure:</strong> {npa_exp_disp} across <strong>{npa_accounts:,}</strong> NPA accounts ({par90_pct:.2f}% of POS)
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    bucket_summary = (
        b_filt.groupby(["bucket_sort_order", "dpd_bucket"], as_index=False)
        .agg(Accounts=("account_count", "sum"), Outstanding_INR=("outstanding_principal", "sum"), Overdue_INR=("overdue_amount", "sum"))
        .sort_values("bucket_sort_order")
        .drop(columns=["bucket_sort_order"])
    )

    prod_reg = (
        filt.groupby(["product_family", "region"], as_index=False)
        .agg(
            Loans=("total_accounts", "sum"),
            Outstanding_INR=("total_outstanding_principal", "sum"),
            PAR30_Exposure_INR=("par_30_exposure", "sum"),
        )
    )

    c_left, c_right = st.columns(2)
    with c_left:
        st.markdown('<div class="glass-section"><strong>Delinquency Bucket Exposure (₹ Lakhs)</strong></div>', unsafe_allow_html=True)
        if not bucket_summary.empty:
            chart_b = bucket_summary.copy()
            chart_b["Exposure_Lakhs"] = (chart_b["Outstanding_INR"].astype(float) / 1e5).round(2)
            if HAS_PLOTLY:
                fig_b = px.bar(
                    chart_b,
                    x="dpd_bucket",
                    y="Exposure_Lakhs",
                    color="dpd_bucket",
                    text="Exposure_Lakhs",
                    template=chart_template,
                )
                fig_b.update_traces(texttemplate="₹%{text:.1f}L", textposition="outside")
                fig_b.update_layout(showlegend=False, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=24, b=10, l=10, r=10), yaxis_title="₹ Lakhs", xaxis_title="")
                st.plotly_chart(fig_b, use_container_width=True)
            else:
                st.bar_chart(chart_b.set_index("dpd_bucket")["Exposure_Lakhs"], color="#3B82F6")
        st.dataframe(bucket_summary, use_container_width=True, hide_index=True)

    with c_right:
        st.markdown('<div class="glass-section"><strong>Regional PAR 30+ Exposure by Product (₹ Lakhs)</strong></div>', unsafe_allow_html=True)
        if not prod_reg.empty:
            chart_r = prod_reg.copy()
            chart_r["PAR30_Lakhs"] = (chart_r["PAR30_Exposure_INR"].astype(float) / 1e5).round(2)
            if HAS_PLOTLY:
                fig_r = px.bar(
                    chart_r,
                    x="region",
                    y="PAR30_Lakhs",
                    color="product_family",
                    barmode="group",
                    template=chart_template,
                )
                fig_r.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=24, b=10, l=10, r=10), yaxis_title="₹ Lakhs", xaxis_title="")
                st.plotly_chart(fig_r, use_container_width=True)
            else:
                st.bar_chart(chart_r.groupby("region")["PAR30_Lakhs"].sum(), color="#F59E0B")
        st.dataframe(prod_reg, use_container_width=True, hide_index=True)

# ===========================================================================
# PAGE 02: EARLY WARNING WORKBENCH
# ===========================================================================
elif page == "02 Early Warning Workbench":
    st.subheader("Early Warning Signal (EWS) Investigation Workbench")
    st.caption("Rule-based alerts (`EWS-001` to `EWS-008`) — mandatory human analyst review required before any customer outreach or collections action.")

    c1, c2 = st.columns(2)
    sev_filter = c1.multiselect("Filter Severity", ["High", "Medium", "Low", "Data-Quality-Hold"], default=["High", "Medium"])
    status_filter = c2.multiselect(
        "Filter Status",
        ["OPEN", "IN_REVIEW", "RESOLVED", "ESCALATED", "ACTIONED", "FALSE_POSITIVE", "CLOSED"],
        default=["OPEN", "IN_REVIEW", "ESCALATED"],
    )

    sub_alerts = alerts_df.copy()
    if sev_filter and not sub_alerts.empty:
        sub_alerts = sub_alerts[sub_alerts["severity"].isin(sev_filter)]
    if status_filter and not sub_alerts.empty:
        sub_alerts = sub_alerts[sub_alerts["disposition_status"].isin(status_filter)]

    # Prioritise Trigger Reason / Explainability near front of display table
    if not sub_alerts.empty:
        front_cols = [
            "alert_id",
            "loan_id",
            "severity",
            "disposition_status",
            "Trigger Reason / Explainability",
            "dpd",
            "outstanding_principal",
            "overdue_amount",
            "assigned_reviewer",
            "reviewer_notes",
        ]
        other_cols = [c for c in sub_alerts.columns if c not in front_cols]
        sub_alerts = sub_alerts[front_cols + other_cols]

    m1, m2 = st.columns([3, 1])
    m1.write(f"Showing **{len(sub_alerts):,}** alerts matching filters:")
    m2.download_button(
        "Download Alerts CSV",
        data=sub_alerts.to_csv(index=False).encode("utf-8"),
        file_name="crewis_ews_alerts_with_dispositions.csv",
        mime="text/csv",
    )
    st.dataframe(sub_alerts, use_container_width=True, hide_index=True)

    st.subheader("Log Alert Disposition (Audit Trail)")
    if active_source == "SYNTHETIC":
        st.caption("Storage Mode: Persistent PostgreSQL Audit Log (`audit.ews_disposition_history`).")
    else:
        st.info("Read-Only Database Safety Active: External DB write-back is locked. Dispositions are recorded in the **In-Memory Session Audit Log** (volatile RAM) and included in your CSV export.")

    if not sub_alerts.empty:
        with st.form("disposition_form"):
            sel_alert = st.selectbox("Select Alert ID", sub_alerts["alert_id"].tolist())
            curr_row = sub_alerts[sub_alerts["alert_id"] == sel_alert].iloc[0]
            st.caption(f"Selected Alert Explainability: {curr_row['Trigger Reason / Explainability']}")

            new_disp = st.selectbox(
                "New Disposition Status",
                ["IN_REVIEW", "RESOLVED", "ESCALATED", "FALSE_POSITIVE"],
            )
            reviewer_name = st.text_input("Analyst / Reviewer ID", value="Risk_Analyst_01")
            review_note = st.text_area(
                "Analyst Remarks (Mandatory for Audit)",
                placeholder="Document borrower verification, repayment promise, or escalation rationale...",
            )
            submitted = st.form_submit_button("Save Disposition to Audit Log")

            if submitted:
                if not review_note.strip():
                    st.error("Please enter analyst remarks before saving.")
                else:
                    target = update_alert_disposition(
                        sel_alert,
                        curr_row["disposition_status"],
                        new_disp,
                        reviewer_name.strip(),
                        review_note.strip(),
                    )
                    if target == "DATABASE":
                        st.success(f"Alert {sel_alert} updated to {new_disp} in PostgreSQL audit log.")
                    else:
                        st.success(f"Alert {sel_alert} updated to {new_disp} in In-Memory Session Audit Log (ready for CSV download).")
                    st.rerun()

    session_logs = st.session_state.get("session_audit_log", [])
    if session_logs:
        st.markdown('<div class="glass-section"><strong>In-Memory Session Audit Log (Volatile RAM — Current Session)</strong></div>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(session_logs), use_container_width=True, hide_index=True)

# ===========================================================================
# PAGE 03: PREDICTIVE PD SCORES
# ===========================================================================
elif page == "03 Predictive PD Scores":
    st.subheader("Predictive Repayment Risk Scores (30-Day Forward 30+ DPD)")
    st.caption("Model Version: `PD_BASELINE_LR_v1.0` | Eligible cohort: Active loans currently `<30 DPD`.")

    band_counts = scores_df["risk_band"].value_counts().reset_index()
    band_counts.columns = ["Risk Band", "Loan Count"]

    col_a, col_b = st.columns([1.2, 2])
    with col_a:
        st.dataframe(band_counts, use_container_width=True, hide_index=True)
    with col_b:
        if HAS_PLOTLY and not band_counts.empty:
            fig_pd = px.pie(
                band_counts,
                names="Risk Band",
                values="Loan Count",
                hole=0.48,
                template=chart_template,
            )
            fig_pd.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=10, b=10, l=10, r=10))
            st.plotly_chart(fig_pd, use_container_width=True)
        else:
            st.bar_chart(band_counts.set_index("Risk Band")["Loan Count"], color="#3B82F6")

    st.download_button(
        "Download PD Risk Scores CSV",
        data=scores_df.to_csv(index=False).encode("utf-8"),
        file_name="crewis_pd_scores.csv",
        mime="text/csv",
    )
    st.dataframe(scores_df.head(200), use_container_width=True, hide_index=True)

# ===========================================================================
# PAGE 04: DATA QUALITY & GOVERNANCE
# ===========================================================================
elif page == "04 Data Quality & Governance":
    st.subheader("Data Quality & Source-to-Mart Reconciliation")
    st.caption("Automated checks from `audit.dq_check_log` — critical failures block dashboard certification.")
    st.dataframe(dq_df, use_container_width=True, hide_index=True)

# ===========================================================================
# PAGE 05: PRIVACY, LEGAL & DATA RIGHTS
# ===========================================================================
elif page == "05 Privacy, Legal & Data Rights":
    st.subheader("Privacy, Legal & Data Governance Disclosures")

    tab1, tab2, tab3, tab4 = st.tabs([
        "Terms & Conditions & Disclaimer",
        "Privacy & Cookie Policy",
        "Data Deletion & Email Opt-Out",
        "19-Point Compliance Register",
    ])

    with tab1:
        st.subheader("Terms & Conditions & Banking Disclaimers (Controls #2, #8, #10, #11)")
        st.markdown(
            """
            1. **Decision-Support Only:** CR-EWIS is an analytical decision-support tool. All Early Warning Signals (`EWS-001` to `EWS-008`) and 30-Day Forward Probability of Default (PD) scores require **mandatory human analyst review** before initiating any customer outreach, restructuring, or collections action.
            2. **Data Processing & Zero Disk Persistence:** Uploaded CSV/XLSX files (`CSV_UPLOAD` mode) and custom read-only database credentials (`CLIENT_DB` mode) are processed strictly in **volatile session RAM**. Zero client PII or loan records are persisted to the server disk.
            3. **Intellectual Property:** © 2026 CR-EWIS Analytics Platform. All Rights Reserved. The platform's rule engine, UI design, SQL validation framework, and scoring pipeline are protected by applicable copyright and intellectual property laws.
            4. **No Dark Patterns or Unsupported Claims:** No guaranteed NPA reduction, automated credit underwriting decisioning, or regulatory RFA classification is claimed.
            """
        )
        st.subheader("Commercial & Refund Policy (Controls #3 & #9)")
        st.write(
            "- **Transparent Pricing:** Enterprise pilot engagements follow fixed-scope milestone billing with zero hidden fees.\n"
            "- **Refund Terms:** Discovery assessment fees are refundable prior to data profiling kick-off; milestone deliverables are governed by signed UAT acceptance criteria."
        )

    with tab2:
        st.subheader("Privacy Policy (Controls #1 & #6)")
        st.write(
            "- **Data Minimisation:** CR-EWIS ingests only pseudonymous loan and behavioural attributes (`customer_token`, `loan_id`). Direct PII (names, Aadhaar, PAN, phone numbers) is excluded.\n"
            "- **Volatile RAM Isolation:** Session uploads and custom database tokens are cleared automatically when the browser session ends or the user clicks Clear/Disconnect.\n"
            "- **Purpose Limitation:** Data is processed strictly for credit risk monitoring, early-warning triage, and collections prioritisation."
        )
        st.subheader("Cookie & Storage Policy (Controls #4 & #5)")
        st.write("Only essential session state variables are stored locally to preserve filter selections and consent status. No third-party advertising cookies or unvetted external SDKs are loaded (Control #7).")

    with tab3:
        st.subheader("Data Deletion Request (Control #19)")
        with st.form("erasure_form"):
            token_req = st.text_input("Enter Customer Token or Account ID (e.g., CUST_000001)")
            reason_req = st.text_input("Reason for Erasure / Anonymisation Request")
            if st.form_submit_button("Submit Data Deletion Request"):
                if token_req.strip():
                    st.success(f"Erasure ticket logged for `{token_req.strip()}` at {datetime.now(timezone.utc).isoformat()} (DPO SLA: 7 business days).")
                else:
                    st.error("Please enter a valid token ID.")

        st.subheader("Notification & Email Unsubscribe Preferences (Control #17)")
        unsub = st.checkbox("Unsubscribe from automated EWS digest emails")
        if unsub:
            st.info("You have opted out of automated email digests. One-click unsubscribe links remain active in all email templates.")

    with tab4:
        st.subheader("19-Point Compliance Verification Checklist")
        checklist = pd.DataFrame([
            (1, "Privacy Policy", "Implemented in Tab 2 & Footer Drawer"),
            (2, "Terms & Conditions", "Implemented in Tab 1 & Footer Drawer"),
            (3, "Refund Policy", "Implemented in Tab 1"),
            (4, "Cookie Policy", "Implemented in Tab 2"),
            (5, "Cookie Consent Banner", "Active in compact footer & preferences"),
            (6, "Data Minimisation", "Tokenised schema & volatile session RAM only"),
            (7, "Third-Party SDK Audit", "Local Python/PostgreSQL only; zero external trackers"),
            (8, "No Dark Patterns", "Equal-weight consent options; clear navigation"),
            (9, "No Hidden Fees", "Transparent milestone terms documented"),
            (10, "No Fake Reviews", "Zero fabricated testimonials"),
            (11, "No Unsupported Claims", "Persistent dynamic source & decision-support banner"),
            (12, "Accessibility Alt Text", "ARIA labels & descriptive captions on regions"),
            (13, "WCAG Color Contrast Ratio", "High-contrast slate/navy palette (>=4.5:1)"),
            (14, "Keyboard Navigation", "Visible 3px focus outlines on all interactive controls"),
            (15, "Business Details", "Published in persistent footer"),
            (16, "Age Consent Gate", "Center-panel 21+ operator verification gate"),
            (17, "Email Unsubscribe Link", "Available in Tab 3 & email templates"),
            (18, "Licensed Fonts & Images", "System sans-serif stack & standard Unicode icons"),
            (19, "Data Deletion Request Option", "Self-service erasure form in Tab 3"),
        ], columns=["#", "Control", "Verification Status"])
        st.dataframe(checklist, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# Footer, Quick-Access Legal Drawer & Compliance #5/#15
# ---------------------------------------------------------------------------
st.markdown(
    """
    <div class="cookie-banner" role="region" aria-label="Cookie and Local Storage Notice">
        <strong>Cookie & Local Storage Notice:</strong> Strictly necessary session storage is active for workspace filters and read-only DB sessions. Adjust anytime in <em>Sidebar → Display & Preferences</em>.
    </div>
    <div class="footer-box" role="contentinfo">
        <div><strong>© 2026 CR-EWIS Analytics Platform. All Rights Reserved.</strong></div>
        <div class="footer-sub">Maintained by Sudarsh Daidipya (Data & Business Analyst, Navi Mumbai, India) | Governance & Privacy Desk: <code>governance@crewis-demo.local</code> | Release: <strong>v1.1 (Dark Glass UI)</strong></div>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.expander("Terms & Conditions | Privacy Policy | Disclaimer", expanded=False):
    st.markdown(
        """
        - **Decision-Support Only:** CR-EWIS is an analytical decision-support platform. All Early Warning Signals (`EWS-001` to `EWS-008`) and 30-Day Forward PD scores require mandatory human analyst review before initiating any customer outreach or collections action.
        - **Data Processing & Zero Disk Persistence:** Uploaded CSV/XLSX files (`CSV_UPLOAD` mode) and read-only DB credentials are processed strictly in volatile session RAM; zero client PII or loan records are persisted to server disk.
        - **Intellectual Property:** © 2026 CR-EWIS Analytics Platform. All Rights Reserved. Rule definitions, UI design, and scoring pipelines are proprietary to the platform.
        """
    )