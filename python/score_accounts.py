"""
File: python/score_accounts.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Score active accounts (<30 DPD eligible) and write calibrated PD scores + reason codes
         to PostgreSQL `mart.fact_risk_score` with full model lineage.
"""

import json
import os
from datetime import date
from pathlib import Path

import joblib
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

MODEL_VERSION = "PD_BASELINE_LR_v1.0_SYNTH"
MODEL_PATH = Path(f"deployment/models/{MODEL_VERSION}.joblib")
FEATURE_SNAPSHOT_ID = "FEAT_SNAP_20261218_01"


def get_db_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "crewis_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD") or os.getenv("POSTGRES_PASSWORD") or os.getenv("PGPASSWORD", ""),
    )


def assign_risk_band(prob: float) -> str:
    if prob < 0.15:
        return "Low"
    if prob < 0.35:
        return "Medium"
    if prob < 0.60:
        return "High"
    return "Very High"


def derive_reason_codes(row: pd.Series) -> list[str]:
    reasons = []
    if row["dpd_at_score_date"] > 0:
        reasons.append(f"Current delinquency ({int(row['dpd_at_score_date'])} DPD)")
    if row["bounce_count_90d"] >= 2:
        reasons.append(f"Repeated EMI bounces ({int(row['bounce_count_90d'])} in 90d)")
    elif row["bounce_count_90d"] == 1:
        reasons.append("Recent EMI bounce observed")
    if row["partial_count_90d"] >= 1:
        reasons.append(f"Partial instalment payments ({int(row['partial_count_90d'])})")
    if row["broken_ptp_prior"] >= 1:
        reasons.append("Prior broken Promise-to-Pay")
    if row["bureau_score_band"] in ("<650", "650-699"):
        reasons.append(f"Sub-700 bureau band ({row['bureau_score_band']})")
    if row["payment_ratio_3m"] is not None and row["payment_ratio_3m"] < 0.85:
        reasons.append(f"Low 3M repayment ratio ({row['payment_ratio_3m']:.2f})")
    return reasons[:3] if reasons else ["Stable repayment behaviour"]


def main():
    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"Model artifact missing at {MODEL_PATH}. Run train_baseline_model.py first.")

    model = joblib.load(MODEL_PATH)

    query = """
    WITH latest_dt AS (
        SELECT MAX(snapshot_date) AS as_of_date FROM mart.fact_loan_snapshot
    ),
    base AS (
        SELECT
            s.loan_key,
            s.loan_id,
            s.snapshot_date AS score_date,
            s.snapshot_date_key AS score_date_key,
            s.dpd AS dpd_at_score_date,
            s.overdue_amount AS overdue_at_score_date,
            s.outstanding_principal AS principal_at_score_date,
            s.account_status,
            s.months_on_book,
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
            c.bureau_score_band
        FROM mart.fact_loan_snapshot s
        CROSS JOIN latest_dt d
        JOIN mart.dim_loan l ON s.loan_key = l.loan_key
        JOIN mart.dim_product p ON s.product_key = p.product_key
        JOIN mart.dim_branch b ON s.branch_key = b.branch_key
        JOIN mart.dim_customer c ON s.customer_key = c.customer_key
        WHERE s.snapshot_date = d.as_of_date
    ),
    pay_agg AS (
        SELECT
            b.loan_id,
            COUNT(fp.payment_txn_id) FILTER (
                WHERE fp.payment_status IN ('FAILED', 'BOUNCED')
                  AND fp.payment_date <= b.score_date
                  AND fp.payment_date >= b.score_date - INTERVAL '90 days'
            ) AS bounce_count_90d,
            COUNT(fp.payment_txn_id) FILTER (
                WHERE fp.payment_status = 'PARTIAL'
                  AND fp.payment_date <= b.score_date
                  AND fp.payment_date >= b.score_date - INTERVAL '90 days'
            ) AS partial_count_90d,
            COALESCE(SUM(fp.payment_amount) FILTER (
                WHERE fp.payment_status IN ('SUCCESS', 'PARTIAL')
                  AND fp.payment_date <= b.score_date
                  AND fp.payment_date >= b.score_date - INTERVAL '90 days'
            ), 0) AS paid_amt_90d
        FROM base b
        LEFT JOIN mart.fact_payment fp ON b.loan_id = fp.loan_id
        GROUP BY b.loan_id
    ),
    coll_agg AS (
        SELECT
            b.loan_id,
            COUNT(fca.activity_id) FILTER (
                WHERE fca.activity_date <= b.score_date
            ) AS outreach_count_prior,
            COUNT(fca.activity_id) FILTER (
                WHERE fca.activity_date <= b.score_date
                  AND fca.outcome_code = 'CONTACTED_PTP' AND fca.ptp_kept_flag IS FALSE
            ) AS broken_ptp_prior
        FROM base b
        LEFT JOIN mart.fact_collection_activity fca ON b.loan_id = fca.loan_id
        GROUP BY b.loan_id
    )
    SELECT
        b.*,
        ROUND(b.principal_at_score_date / NULLIF(b.sanctioned_amount, 0), 4) AS principal_utilization_ratio,
        ROUND(b.overdue_at_score_date / NULLIF(b.emi_amount, 0), 4) AS overdue_to_emi_ratio,
        pa.bounce_count_90d,
        pa.partial_count_90d,
        ROUND(pa.paid_amt_90d / NULLIF(b.emi_amount * 3, 0), 4) AS payment_ratio_3m,
        ca.outreach_count_prior,
        ca.broken_ptp_prior
    FROM base b
    JOIN pay_agg pa ON b.loan_id = pa.loan_id
    JOIN coll_agg ca ON b.loan_id = ca.loan_id;
    """

    with get_db_connection() as conn:
        df = pd.read_sql(query, conn)

        eligible_mask = (df["account_status"].isin(["ACTIVE", "RESTRUCTURED"])) & (df["dpd_at_score_date"] < 30)
        eligible_df = df[eligible_mask].copy()
        excluded_df = df[~eligible_mask].copy()

        feature_cols = [
            "dpd_at_score_date", "overdue_at_score_date", "principal_at_score_date",
            "months_on_book", "sanctioned_amount", "interest_rate_pa", "tenor_months",
            "emi_amount", "is_restructured", "principal_utilization_ratio",
            "overdue_to_emi_ratio", "bounce_count_90d", "partial_count_90d",
            "payment_ratio_3m", "outreach_count_prior", "broken_ptp_prior",
            "product_family", "acquisition_channel", "region",
            "employment_type", "income_band", "bureau_score_band",
        ]

        probs = model.predict_proba(eligible_df[feature_cols])[:, 1]
        eligible_df["risk_probability"] = [round(float(p), 4) for p in probs]
        eligible_df["risk_band"] = [assign_risk_band(p) for p in eligible_df["risk_probability"]]
        eligible_df["top_reason_codes"] = [json.dumps(derive_reason_codes(row)) for _, row in eligible_df.iterrows()]
        eligible_df["eligibility_status"] = "ELIGIBLE"

        excluded_df["risk_probability"] = None
        excluded_df["risk_band"] = "Not Scored"
        excluded_df["top_reason_codes"] = [
            json.dumps(["Excluded: Already 30+ DPD" if r.dpd_at_score_date >= 30 else f"Excluded: Account {r.account_status}"])
            for r in excluded_df.itertuples()
        ]
        excluded_df["eligibility_status"] = [
            "EXCLUDED_ALREADY_30PLUS" if r.dpd_at_score_date >= 30 else f"EXCLUDED_{r.account_status}"
            for r in excluded_df.itertuples()
        ]

        combined = pd.concat([eligible_df, excluded_df], ignore_index=True)

        rows_to_insert = [
            (
                int(r.loan_key),
                r.loan_id,
                int(r.score_date_key),
                r.score_date,
                MODEL_VERSION,
                "30+_DPD_IN_NEXT_30D",
                r.eligibility_status,
                None if pd.isna(r.risk_probability) else float(r.risk_probability),
                r.risk_band,
                r.top_reason_codes,
                FEATURE_SNAPSHOT_ID,
                True,
            )
            for r in combined.itertuples()
        ]

        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO mart.fact_risk_score (
                    loan_key, loan_id, score_date_key, score_date, model_version,
                    target_definition, eligibility_status, risk_probability, risk_band,
                    top_reason_codes, feature_snapshot_id, is_synthetic_model
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)
                ON CONFLICT (loan_id, score_date, model_version) DO UPDATE SET
                    eligibility_status = EXCLUDED.eligibility_status,
                    risk_probability = EXCLUDED.risk_probability,
                    risk_band = EXCLUDED.risk_band,
                    top_reason_codes = EXCLUDED.top_reason_codes,
                    scored_at = NOW();
            """, rows_to_insert)
        conn.commit()

    print(f"Scored {len(eligible_df):,} eligible loans; logged {len(excluded_df):,} exclusions in mart.fact_risk_score.")
    print("Risk Band Distribution:")
    print(combined["risk_band"].value_counts().to_string())


if __name__ == "__main__":
    main()