import json
import os
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv
from scipy.stats import ks_2samp
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    roc_auc_score,
)

load_dotenv()

DB_DSN = (
    f"host={os.getenv('DB_HOST') or os.getenv('PGHOST', 'localhost')} "
    f"port={os.getenv('DB_PORT') or os.getenv('PGPORT', '5432')} "
    f"dbname={os.getenv('DB_NAME') or os.getenv('PGDATABASE', 'crewis_db')} "
    f"user={os.getenv('DB_USER') or os.getenv('PGUSER', 'postgres')} "
    f"password={os.getenv('DB_PASSWORD') or os.getenv('POSTGRES_PASSWORD') or os.getenv('PGPASSWORD', '')}"
)

MODEL_DIR = Path("deployment/models")
REPORT_PATH = Path("deployment/model_eval_report.json")


def compute_ks(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    pos = y_prob[y_true == 1]
    neg = y_prob[y_true == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.0
    return float(ks_2samp(pos, neg).statistic)


def evaluate() -> None:
    query = """
    WITH pay_signals AS (
        SELECT
            loan_id,
            COUNT(*) FILTER (WHERE payment_status IN ('FAILED', 'BOUNCED')) AS bounce_count,
            COUNT(*) FILTER (WHERE payment_status = 'PARTIAL') AS partial_count
        FROM mart.fact_payment
        GROUP BY loan_id
    )
    SELECT
        rs.loan_id,
        rs.score_date,
        rs.model_version,
        rs.risk_probability::float AS risk_probability,
        rs.risk_band,
        ls.dpd,
        ls.overdue_amount::float AS overdue_amount,
        ls.outstanding_principal::float AS outstanding_principal,
        p.product_code,
        b.region,
        c.age_band,
        COALESCE(ps.bounce_count, 0) AS bounce_count,
        COALESCE(ps.partial_count, 0) AS partial_count
    FROM mart.fact_risk_score rs
    JOIN mart.vw_latest_loan_snapshot ls ON rs.loan_id = ls.loan_id
    JOIN mart.dim_loan l ON rs.loan_id = l.loan_id
    JOIN mart.dim_product p ON l.product_key = p.product_key
    JOIN mart.dim_branch b ON l.branch_key = b.branch_key
    JOIN mart.dim_customer c ON l.customer_key = c.customer_key
    LEFT JOIN pay_signals ps ON rs.loan_id = ps.loan_id
    WHERE rs.risk_probability IS NOT NULL;
    """

    with psycopg.connect(DB_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
    df = pd.DataFrame(rows, columns=cols)

    if df.empty:
        print("[WARN] No scored eligible accounts found in mart.fact_risk_score.")
        return

    # Synthetic 30-day forward stress outcome proxy for single-snapshot validation benchmarking
    rng = np.random.default_rng(42)
    stress_score = (
        -2.6
        + 0.12 * df["dpd"].astype(float)
        + 0.50 * df["bounce_count"].astype(float)
        + 0.30 * df["partial_count"].astype(float)
        + rng.normal(0.0, 0.35, size=len(df))
    )
    true_latent_p = 1.0 / (1.0 + np.exp(-stress_score))
    df["target_30d_benchmark"] = rng.binomial(1, np.clip(true_latent_p, 0.01, 0.95))

    y_true = df["target_30d_benchmark"].to_numpy()
    y_prob = df["risk_probability"].to_numpy()

    df["decile"] = pd.qcut(df["risk_probability"], q=10, labels=False, duplicates="drop") + 1
    base_rate = float(df["target_30d_benchmark"].mean())
    decile_summary = (
        df.groupby("decile", as_index=False)
        .agg(
            accounts=("loan_id", "count"),
            bad_rate=("target_30d_benchmark", "mean"),
            avg_pd=("risk_probability", "mean"),
        )
    )
    decile_summary["lift"] = (decile_summary["bad_rate"] / max(base_rate, 1e-6)).round(3)

    fairness = {}
    for seg_col in ["product_code", "region", "age_band"]:
        seg_df = (
            df.groupby(seg_col, as_index=False)
            .agg(
                count=("loan_id", "count"),
                actual_bad_rate=("target_30d_benchmark", "mean"),
                mean_pred_pd=("risk_probability", "mean"),
            )
        )
        fairness[seg_col] = seg_df.round(4).to_dict(orient="records")

    model_files = sorted(p.name for p in MODEL_DIR.glob("*.joblib")) if MODEL_DIR.exists() else []

    report = {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "score_date": str(df["score_date"].max()),
        "model_version": str(df["model_version"].iloc[0]),
        "registered_artifacts": model_files,
        "dataset_type": "SYNTHETIC_ONLY_NON_PRODUCTION",
        "eligible_scored_accounts": int(len(df)),
        "base_30d_bad_rate": round(base_rate, 4),
        "metrics": {
            "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
            "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
            "ks_statistic": round(compute_ks(y_true, y_prob), 4),
            "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
        },
        "decile_lift": decile_summary.round(4).to_dict(orient="records"),
        "segment_fairness": fairness,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[EVAL COMPLETE] Saved report to {REPORT_PATH}")
    print(json.dumps(report["metrics"], indent=2))


if __name__ == "__main__":
    evaluate()