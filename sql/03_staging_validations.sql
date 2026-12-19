-- ============================================================================
-- File: sql/03_staging_validations.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Automated Data Quality & Reconciliation Checks logged to audit.dq_check_log
-- ============================================================================

WITH latest_batch AS (
    SELECT batch_id
    FROM audit.etl_batch_log
    ORDER BY started_at DESC
    LIMIT 1
),
checks AS (
    -- DQ-01: Negative Outstanding Principal or Overdue Check
    SELECT
        'mart.fact_loan_snapshot' AS table_name,
        'DQ-01_NON_NEGATIVE_BALANCES' AS rule_name,
        'CRITICAL' AS severity,
        COUNT(*)::INT AS records_checked,
        COUNT(*) FILTER (WHERE outstanding_principal < 0 OR overdue_amount < 0 OR dpd < 0)::INT AS records_failed
    FROM mart.fact_loan_snapshot

    UNION ALL

    -- DQ-02: Duplicate Loan Snapshot Grain Check (loan_id + snapshot_date)
    SELECT
        'mart.fact_loan_snapshot',
        'DQ-02_UNIQUE_LOAN_SNAPSHOT_GRAIN',
        'CRITICAL',
        COUNT(*)::INT,
        (COUNT(*) - COUNT(DISTINCT (loan_id, snapshot_date)))::INT
    FROM mart.fact_loan_snapshot

    UNION ALL

    -- DQ-03: Origination Date <= Snapshot Date Integrity
    SELECT
        'mart.fact_loan_snapshot',
        'DQ-03_ORIGINATION_BEFORE_SNAPSHOT',
        'HIGH',
        COUNT(*)::INT,
        COUNT(*) FILTER (WHERE l.origination_date > s.snapshot_date)::INT
    FROM mart.fact_loan_snapshot s
    JOIN mart.dim_loan l ON s.loan_key = l.loan_key

    UNION ALL

    -- DQ-04: Payment Amount Integrity & Status Domain Check
    SELECT
        'mart.fact_payment',
        'DQ-04_VALID_PAYMENT_STATUS_AND_AMOUNT',
        'CRITICAL',
        COUNT(*)::INT,
        COUNT(*) FILTER (
            WHERE payment_amount < 0
               OR payment_status NOT IN ('SUCCESS', 'FAILED', 'BOUNCED', 'PENDING', 'REVERSED', 'PARTIAL')
        )::INT
    FROM mart.fact_payment

    UNION ALL

    -- DQ-05: Repayment Schedule Consistency (amount_paid <= total_due)
    SELECT
        'mart.fact_repayment_schedule',
        'DQ-05_PAID_NOT_EXCEEDING_DUE',
        'HIGH',
        COUNT(*)::INT,
        COUNT(*) FILTER (WHERE amount_paid > total_due + 0.01)::INT
    FROM mart.fact_repayment_schedule

    UNION ALL

    -- DQ-06: Data Minimisation Check (Ensure all customers are marked synthetic)
    SELECT
        'mart.dim_customer',
        'DQ-06_SYNTHETIC_FLAG_ENFORCED',
        'CRITICAL',
        COUNT(*)::INT,
        COUNT(*) FILTER (WHERE is_synthetic IS NOT TRUE)::INT
    FROM mart.dim_customer
)
INSERT INTO audit.dq_check_log (
    batch_id, table_name, rule_name, severity,
    records_checked, records_failed, pass_rate_pct, passed
)
SELECT
    lb.batch_id,
    c.table_name,
    c.rule_name,
    c.severity,
    c.records_checked,
    c.records_failed,
    CASE
        WHEN c.records_checked = 0 THEN 100.00
        ELSE ROUND(((c.records_checked - c.records_failed)::NUMERIC / c.records_checked) * 100, 2)
    END AS pass_rate_pct,
    (c.records_failed = 0) AS passed
FROM checks c
CROSS JOIN latest_batch lb;

-- Display DQ Audit Summary
SELECT
    rule_name,
    table_name,
    severity,
    records_checked,
    records_failed,
    pass_rate_pct,
    passed
FROM audit.dq_check_log
ORDER BY dq_log_id DESC
LIMIT 6;