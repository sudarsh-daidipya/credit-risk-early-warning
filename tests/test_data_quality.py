"""
File: tests/test_data_quality.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Automated Pytest UAT & Data Quality checks against PostgreSQL 19 (`crewis_db`).
Covers BRD Section 12.2 (UAT-001, UAT-002, UAT-004, UAT-005, UAT-009) & 19-point governance.
"""

import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()


def get_conn():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "crewis_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def test_database_and_schemas_exist():
    """Verify crewis_db contains raw, staging, mart, and audit schemas."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT schema_name FROM information_schema.schemata
            WHERE schema_name IN ('raw', 'staging', 'mart', 'audit');
            """
        )
        schemas = {row[0] for row in cur.fetchall()}
    assert schemas == {"raw", "staging", "mart", "audit"}


def test_uat_001_no_negative_balances_or_dpd():
    """UAT-001: Outstanding principal, overdue amount, and DPD must be non-negative."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) FROM mart.fact_loan_snapshot
            WHERE outstanding_principal < 0 OR overdue_amount < 0 OR dpd < 0;
            """
        )
        bad_rows = cur.fetchone()[0]
    assert bad_rows == 0


def test_uat_002_dpd_bucket_mapping_consistency():
    """UAT-002: Verify DPD values align strictly with assigned DPD buckets."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) FROM mart.fact_loan_snapshot
            WHERE (dpd = 0 AND dpd_bucket <> 'Current')
               OR (dpd BETWEEN 1 AND 30 AND dpd_bucket <> '01-30')
               OR (dpd BETWEEN 31 AND 60 AND dpd_bucket <> '31-60')
               OR (dpd BETWEEN 61 AND 90 AND dpd_bucket <> '61-90')
               OR (dpd > 90 AND dpd_bucket <> '90+');
            """
        )
        mismatches = cur.fetchone()[0]
    assert mismatches == 0


def test_uat_004_unique_loan_snapshot_grain():
    """UAT-004: Ensure no duplicate (loan_id, snapshot_date) rows exist."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) - COUNT(DISTINCT (loan_id, snapshot_date))
            FROM mart.fact_loan_snapshot;
            """
        )
        dups = cur.fetchone()[0]
    assert dups == 0


def test_uat_005_ews_alerts_generated_with_valid_rules():
    """UAT-005: Verify EWS alerts exist and map only to approved rule IDs."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM mart.fact_ews_alert;")
        total_alerts = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM mart.fact_ews_alert
            WHERE rule_id NOT IN ('EWS-001','EWS-002','EWS-003','EWS-004','EWS-005','EWS-006','EWS-007','EWS-008');
            """
        )
        invalid_rules = cur.fetchone()[0]
    assert total_alerts > 0
    assert invalid_rules == 0


def test_uat_009_model_eligibility_exclusion_enforced():
    """UAT-009: Accounts already >=30 DPD at score date must not receive a PD score."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mart.fact_risk_score r
            JOIN mart.fact_loan_snapshot s
              ON r.loan_id = s.loan_id AND r.score_date = s.snapshot_date
            WHERE s.dpd >= 30 AND r.risk_probability IS NOT NULL;
            """
        )
        leaked_scores = cur.fetchone()[0]
    assert leaked_scores == 0


def test_governance_data_minimisation_and_synthetic_flag():
    """Compliance #6 & #11: Ensure all customer records are marked synthetic and tokenised."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM mart.dim_customer WHERE is_synthetic IS NOT TRUE;")
        non_synth = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM mart.dim_customer WHERE customer_token NOT LIKE 'CUST_%';")
        bad_tokens = cur.fetchone()[0]
    assert non_synth == 0
    assert bad_tokens == 0


def test_governance_19_controls_present_in_ui():
    """Verify Streamlit UI implements all required privacy, cookie, accessibility, and legal controls."""
    ui_code = Path("app/streamlit_app.py").read_text(encoding="utf-8")
    required_markers = [
        "Privacy Policy",
        "Terms & Conditions",
        "Refund Policy",
        "Cookie & Storage Policy",
        "Cookie & Local Storage Notice",
        "Data Minimisation",
        "Third-Party SDK Audit",
        "No Dark Patterns",
        "No Hidden Fees",
        "No Fake Reviews",
        "Synthetic Data & Decision-Support Notice",
        "Accessibility Alt Text",
        "WCAG Color Contrast Ratio",
        "Keyboard Navigation",
        "Business Details",
        "Confirm Authorised Adult Operator (21+)",
        "Unsubscribe from automated EWS digest emails",
        "Licensed Fonts & Images",
        "Data Deletion Request",
    ]
    for marker in required_markers:
        assert marker in ui_code, f"Missing compliance control in UI: {marker}"
