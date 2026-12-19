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


@pytest.fixture
def db_conn():
    with psycopg.connect(DB_DSN, autocommit=True) as conn:
        yield conn


def test_uat003_reversed_payments_excluded_from_net_collections(db_conn):
    """RULE-05 & UAT-003: Reversed/Failed/Bounced payments must never count as successful collections."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'mart'
              AND table_name = 'vw_collections_performance';
            """
        )
        view_cols = [r[0] for r in cur.fetchall()]
        assert len(view_cols) > 0, "mart.vw_collections_performance view not found"

        coll_col = next(
            (c for c in view_cols if "collect" in c and ("amt" in c or "amount" in c or "total" in c or "sum" in c)),
            next((c for c in view_cols if "collect" in c and "rate" not in c and "eff" not in c and "pct" not in c), None),
        )
        assert coll_col is not None, f"Could not find collection amount column in {view_cols}"

        cur.execute(
            """
            SELECT COALESCE(SUM(payment_amount), 0)
            FROM mart.fact_payment
            WHERE payment_status IN ('SUCCESS', 'PARTIAL');
            """
        )
        eligible_collections_sum = cur.fetchone()[0]

        cur.execute(f"SELECT COALESCE(SUM({coll_col}), 0) FROM mart.vw_collections_performance;")
        view_collected_sum = cur.fetchone()[0]

    assert view_collected_sum == eligible_collections_sum


def test_uat005_no_duplicate_active_ews_alerts_within_cooldown(db_conn):
    """UAT-005: Same loan_id + rule_id cannot have >1 OPEN alert simultaneously."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT loan_id, rule_id, COUNT(*)
            FROM mart.fact_ews_alert
            WHERE disposition_status = 'OPEN'
            GROUP BY loan_id, rule_id
            HAVING COUNT(*) > 1;
            """
        )
        duplicates = cur.fetchall()

    assert len(duplicates) == 0, f"Duplicate OPEN alerts found: {duplicates}"


def test_ews008_data_quality_hold_severity(db_conn):
    """EWS-008 alerts must be tagged as Data-Quality-Hold, never behavioural High risk."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mart.fact_ews_alert
            WHERE rule_id = 'EWS-008'
              AND LOWER(severity) NOT LIKE '%data%';
            """
        )
        invalid_count = cur.fetchone()[0]

    assert invalid_count == 0


def test_uat006_ews_disposition_audit_table_exists(db_conn):
    """UAT-006: Audit table for disposition history must be queryable with required columns."""
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'audit'
              AND table_name = 'ews_disposition_history';
            """
        )
        cols = {r[0] for r in cur.fetchall()}

    expected = {"alert_id", "old_status", "new_status", "changed_by", "changed_at"}
    assert expected.issubset(cols), f"Missing audit columns: {expected - cols}"