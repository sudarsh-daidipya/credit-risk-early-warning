import os
import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()

DB_DSN = (
    f"host={os.getenv('DB_HOST') or os.getenv('PGHOST', 'localhost')} "
    f"port={os.getenv('DB_PORT') or os.getenv('PGPORT', '5432')} "
    f"dbname={os.getenv('DB_NAME') or os.getenv('PGDATABASE', 'crewis_db')} "
    f"user={os.getenv('DB_USER') or os.getenv('PGUSER', 'postgres')} "
    f"password={os.getenv('DB_PASSWORD') or os.getenv('POSTGRES_PASSWORD') or os.getenv('PGPASSWORD', '')}"
)


@pytest.fixture(scope="module")
def db_conn():
    with psycopg.connect(DB_DSN) as conn:
        yield conn


def test_uat009_ineligible_accounts_have_null_probability(db_conn):
    """UAT-009: Accounts with DPD >= 30 or CLOSED status must NOT receive a numeric PD score."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mart.fact_risk_score rs
            JOIN mart.vw_latest_loan_snapshot ls ON rs.loan_id = ls.loan_id
            WHERE (ls.dpd >= 30 OR ls.account_status = 'CLOSED')
              AND rs.risk_probability IS NOT NULL;
            """
        )
        leaked_scores = cur.fetchone()[0]

    assert leaked_scores == 0, f"{leaked_scores} ineligible loans received numeric PD scores!"


def test_uat010_valid_probability_bounds_and_version_lineage(db_conn):
    """UAT-010: Every scored record must have 0 <= PD <= 1, non-null model_version & score_date."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mart.fact_risk_score
            WHERE risk_probability IS NOT NULL
              AND (
                  risk_probability < 0.0
                  OR risk_probability > 1.0
                  OR model_version IS NULL
                  OR score_date IS NULL
              );
            """
        )
        bad_rows = cur.fetchone()[0]

    assert bad_rows == 0