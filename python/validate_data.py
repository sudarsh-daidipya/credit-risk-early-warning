import os
import sys
import psycopg
from dotenv import load_dotenv

load_dotenv()

DB_DSN = (
    f"host={os.getenv('DB_HOST') or os.getenv('PGHOST', 'localhost')} "
    f"port={os.getenv('DB_PORT') or os.getenv('PGPORT', '5432')} "
    f"dbname={os.getenv('DB_NAME') or os.getenv('PGDATABASE', 'crewis_db')} "
    f"user={os.getenv('DB_USER') or os.getenv('PGUSER', 'postgres')} "
    f"password={os.getenv('DB_PASSWORD') or os.getenv('POSTGRES_PASSWORD') or os.getenv('PGPASSWORD', '')}"
)

CERTIFICATION_THRESHOLD = 99.50


def run_validation(batch_id: str | None = None) -> int:
    with psycopg.connect(DB_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'audit'
                  AND table_name = 'dq_check_log';
                """
            )
            col_types = {r[0]: r[1] for r in cur.fetchall()}

            status_col = next(
                (c for c in col_types if c in ("status", "check_status", "result", "outcome", "passed", "is_passed", "pass_flag")),
                None,
            )
            if not status_col:
                print(f"[ERROR] No status/pass column found in audit.dq_check_log. Columns: {list(col_types.keys())}")
                return 1

            is_bool = col_types[status_col] == "boolean"
            pass_predicate = (
                f"{status_col} IS TRUE"
                if is_bool
                else f"UPPER({status_col}::text) IN ('PASS', 'PASSED', 'OK', 'TRUE', '1')"
            )

            checked_col = next((c for c in col_types if c in ("records_checked", "rows_checked", "total_records")), "0")
            failed_col = next((c for c in col_types if c in ("records_failed", "rows_failed", "failed_records")), "0")

            if not batch_id:
                cur.execute(
                    """
                    SELECT batch_id
                    FROM audit.etl_batch_log
                    ORDER BY started_at DESC
                    LIMIT 1;
                    """
                )
                row = cur.fetchone()
                if not row:
                    print("[ERROR] No batch found in audit.etl_batch_log.")
                    return 1
                batch_id = row[0]

            cur.execute(
                f"""
                SELECT
                    COUNT(*) AS total_checks,
                    COUNT(*) FILTER (WHERE {pass_predicate}) AS passed_checks,
                    COALESCE(SUM({checked_col}), 0) AS total_records,
                    COALESCE(SUM({failed_col}), 0) AS failed_records
                FROM audit.dq_check_log
                WHERE batch_id = %s;
                """,
                (batch_id,),
            )
            total_checks, passed_checks, total_records, failed_records = cur.fetchone()

            if total_checks == 0:
                print(f"[ERROR] Zero DQ checks recorded for batch {batch_id}.")
                return 1

            record_pass_pct = (
                ((total_records - failed_records) / total_records) * 100.0
                if total_records > 0
                else (passed_checks / total_checks) * 100.0
            )
            all_critical_passed = passed_checks == total_checks
            certified = all_critical_passed and (record_pass_pct >= CERTIFICATION_THRESHOLD)
            batch_status = "SUCCESS" if certified else "FAILED"

            cur.execute(
                """
                UPDATE audit.etl_batch_log
                SET status = %s,
                    is_certified = %s,
                    completed_at = NOW()
                WHERE batch_id = %s;
                """,
                (batch_status, certified, batch_id),
            )
        conn.commit()

    print(
        f"[DQ GATE] Batch={batch_id} | Checks={passed_checks}/{total_checks} | "
        f"Record Pass={record_pass_pct:.2f}% | is_certified={certified}"
    )
    return 0 if certified else 1


if __name__ == "__main__":
    arg_batch = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(run_validation(arg_batch))