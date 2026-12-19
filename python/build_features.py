"""
File: python/build_features.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Leakage-free feature engineering from PostgreSQL 19 (`crewis_db`) for PD modelling.
Governance: Excludes prohibited/sensitive attributes; marks synthetic data usage explicitly.
"""

import os
from pathlib import Path
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

FEATURE_DIR = Path("data/features")
FEATURE_DIR.mkdir(parents=True, exist_ok=True)


def get_db_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "crewis_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def extract_feature_matrix() -> pd.DataFrame:
    """
    Builds point-in-time borrower & loan features as of the prior snapshot date (t - 30d),
    with target label = 1 if account reaches 30+ DPD on the latest snapshot date (t), else 0.
    Only accounts with DPD < 30 at score date (t - 30d) are eligible for scoring (BRD Sec 9.2).
    """
    query = """
    WITH dates AS (
        SELECT
            MAX(snapshot_date) AS target_date,
            (MAX(snapshot_date) - INTERVAL '30 days')::DATE AS score_date
        FROM mart.fact_loan_snapshot
    ),
    base_cohort AS (
        SELECT
            s_score.loan_key,
            s_score.loan_id,
            d.score_date,
            d.target_date,
            s_score.dpd AS dpd_at_score_date,
            s_score.overdue_amount AS overdue_at_score_date,
            s_score.outstanding_principal AS principal_at_score_date,
            s_score.months_on_book,
            l.sanctioned_amount,
            l.interest_rate_pa,
            l.tenor_months,
            l.emi_amount,
            l.acquisition_channel,
            l.is_restructured::INT AS is_restructured,
            p.product_family,
            b.region,
            c.employment_type,
            c.income_band,
            c.bureau_score_band,
            CASE WHEN s_target.dpd >= 30 THEN 1 ELSE 0 END AS target_30plus_30d
        FROM mart.fact_loan_snapshot s_score
        CROSS JOIN dates d
        JOIN mart.fact_loan_snapshot s_target
            ON s_score.loan_id = s_target.loan_id
           AND s_target.snapshot_date = d.target_date
        JOIN mart.dim_loan l ON s_score.loan_key = l.loan_key
        JOIN mart.dim_product p ON s_score.product_key = p.product_key
        JOIN mart.dim_branch b ON s_score.branch_key = b.branch_key
        JOIN mart.dim_customer c ON s_score.customer_key = c.customer_key
        WHERE s_score.snapshot_date = d.score_date
          AND s_score.account_status IN ('ACTIVE', 'RESTRUCTURED')
          AND s_score.dpd < 30
    ),
    payment_agg AS (
        SELECT
            bc.loan_id,
            COUNT(fp.payment_txn_id) FILTER (
                WHERE fp.payment_status IN ('FAILED', 'BOUNCED')
                  AND fp.payment_date <= bc.score_date
                  AND fp.payment_date >= bc.score_date - INTERVAL '90 days'
            ) AS bounce_count_90d,
            COUNT(fp.payment_txn_id) FILTER (
                WHERE fp.payment_status = 'PARTIAL'
                  AND fp.payment_date <= bc.score_date
                  AND fp.payment_date >= bc.score_date - INTERVAL '90 days'
            ) AS partial_count_90d,
            COALESCE(SUM(fp.payment_amount) FILTER (
                WHERE fp.payment_status IN ('SUCCESS', 'PARTIAL')
                  AND fp.payment_date <= bc.score_date
                  AND fp.payment_date >= bc.score_date - INTERVAL '90 days'
            ), 0) AS paid_amt_90d
        FROM base_cohort bc
        LEFT JOIN mart.fact_payment fp ON bc.loan_id = fp.loan_id
        GROUP BY bc.loan_id
    ),
    collection_agg AS (
        SELECT
            bc.loan_id,
            COUNT(fca.activity_id) FILTER (
                WHERE fca.activity_date <= bc.score_date
            ) AS outreach_count_prior,
            COUNT(fca.activity_id) FILTER (
                WHERE fca.activity_date <= bc.score_date
                  AND fca.outcome_code = 'CONTACTED_PTP'
                  AND fca.ptp_kept_flag IS FALSE
            ) AS broken_ptp_prior
        FROM base_cohort bc
        LEFT JOIN mart.fact_collection_activity fca ON bc.loan_id = fca.loan_id
        GROUP BY bc.loan_id
    )
    SELECT
        bc.*,
        ROUND(bc.principal_at_score_date / NULLIF(bc.sanctioned_amount, 0), 4) AS principal_utilization_ratio,
        ROUND(bc.overdue_at_score_date / NULLIF(bc.emi_amount, 0), 4) AS overdue_to_emi_ratio,
        pa.bounce_count_90d,
        pa.partial_count_90d,
        ROUND(pa.paid_amt_90d / NULLIF(bc.emi_amount * 3, 0), 4) AS payment_ratio_3m,
        ca.outreach_count_prior,
        ca.broken_ptp_prior
    FROM base_cohort bc
    JOIN payment_agg pa ON bc.loan_id = pa.loan_id
    JOIN collection_agg ca ON bc.loan_id = ca.loan_id
    ORDER BY bc.loan_id;
    """

    with get_db_connection() as conn:
        df = pd.read_sql(query, conn)

    out_path = FEATURE_DIR / "pd_training_features.csv"
    df.to_csv(out_path, index=False)
    print(f"Extracted {len(df):,} eligible loan records to {out_path}")
    print(f"Target 30+ DPD transition rate: {df['target_30plus_30d'].mean():.2%}")
    return df


if __name__ == "__main__":
    extract_feature_matrix()