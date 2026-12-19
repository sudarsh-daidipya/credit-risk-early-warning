-- ============================================================================
-- File: sql/06_ews_rules.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Rule-Based Early Warning Engine (EWS-001 to EWS-008) with Cooldown
-- Governance: Decision-support investigation prompts only; never labels fraud/RFA.
-- ============================================================================

WITH latest_snap_date AS (
    SELECT MAX(snapshot_date) AS as_of_date
    FROM mart.fact_loan_snapshot
),
latest_batch AS (
    SELECT batch_id
    FROM audit.etl_batch_log
    ORDER BY started_at DESC
    LIMIT 1
),
snap_paired AS (
    SELECT
        curr.loan_key,
        curr.loan_id,
        curr.snapshot_date,
        curr.snapshot_date_key,
        curr.dpd AS curr_dpd,
        prev.dpd AS prev_dpd,
        curr.overdue_amount AS curr_overdue,
        prev.overdue_amount AS prev_overdue,
        curr.outstanding_principal,
        curr.account_status
    FROM mart.fact_loan_snapshot curr
    CROSS JOIN latest_snap_date d
    LEFT JOIN mart.fact_loan_snapshot prev
        ON curr.loan_id = prev.loan_id
       AND prev.snapshot_date = (d.as_of_date - INTERVAL '30 days')::DATE
    WHERE curr.snapshot_date = d.as_of_date
      AND curr.account_status IN ('ACTIVE', 'RESTRUCTURED')
),
candidate_alerts AS (
    -- EWS-001: Two or more failed/bounced EMI attempts within last 60 days
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-001' AS rule_id,
        sp.snapshot_date_key AS trigger_date_key,
        sp.snapshot_date AS trigger_date,
        'High' AS severity,
        'Repeated payment failure: >=2 bounced/failed EMI attempts in 60 days' AS reason_summary,
        jsonb_build_object(
            'bounce_count_60d', COUNT(*),
            'txn_ids', ARRAY_AGG(fp.payment_txn_id ORDER BY fp.payment_date DESC)
        ) AS evidence_json
    FROM snap_paired sp
    JOIN mart.fact_payment fp ON sp.loan_key = fp.loan_key
    WHERE fp.payment_status IN ('FAILED', 'BOUNCED')
      AND fp.payment_date >= sp.snapshot_date - INTERVAL '60 days'
      AND fp.payment_date <= sp.snapshot_date
    GROUP BY sp.loan_key, sp.loan_id, sp.snapshot_date_key, sp.snapshot_date
    HAVING COUNT(*) >= 2

    UNION ALL

    -- EWS-002: DPD increased by >=15 days since previous comparable snapshot
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-002' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'High' AS severity,
        'Rapid delinquency deterioration: DPD jumped by >=15 days' AS reason_summary,
        jsonb_build_object(
            'prev_dpd', COALESCE(sp.prev_dpd, 0),
            'curr_dpd', sp.curr_dpd,
            'dpd_delta', sp.curr_dpd - COALESCE(sp.prev_dpd, 0)
        ) AS evidence_json
    FROM snap_paired sp
    WHERE (sp.curr_dpd - COALESCE(sp.prev_dpd, 0)) >= 15

    UNION ALL

    -- EWS-003: Account moved from Current (DPD=0) to 1-30 DPD in latest cycle
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-003' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'Medium' AS severity,
        'New delinquency: Account rolled from Current to 1-30 DPD' AS reason_summary,
        jsonb_build_object(
            'prev_dpd', COALESCE(sp.prev_dpd, 0),
            'curr_dpd', sp.curr_dpd,
            'overdue_amount', sp.curr_overdue
        ) AS evidence_json
    FROM snap_paired sp
    WHERE COALESCE(sp.prev_dpd, 0) = 0
      AND sp.curr_dpd BETWEEN 1 AND 30

    UNION ALL

    -- EWS-004: Two or more partial payments in last 90 days
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-004' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'Medium' AS severity,
        'Repeated partial repayment: >=2 partial instalments observed' AS reason_summary,
        jsonb_build_object(
            'partial_count_90d', COUNT(*),
            'total_partial_paid', SUM(fp.payment_amount)
        ) AS evidence_json
    FROM snap_paired sp
    JOIN mart.fact_payment fp ON sp.loan_key = fp.loan_key
    WHERE fp.payment_status = 'PARTIAL'
      AND fp.payment_date >= sp.snapshot_date - INTERVAL '90 days'
      AND fp.payment_date <= sp.snapshot_date
    GROUP BY sp.loan_key, sp.loan_id, sp.snapshot_date_key, sp.snapshot_date
    HAVING COUNT(*) >= 2

    UNION ALL

    -- EWS-005: Broken Promise-to-Pay (PTP due date passed & ptp_kept_flag = FALSE)
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-005' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'High' AS severity,
        'Broken promise-to-pay: PTP due date elapsed without full settlement' AS reason_summary,
        jsonb_build_object(
            'broken_ptp_count', COUNT(*),
            'latest_ptp_due_date', MAX(fca.ptp_due_date),
            'promised_amount', SUM(fca.ptp_amount)
        ) AS evidence_json
    FROM snap_paired sp
    JOIN mart.fact_collection_activity fca ON sp.loan_key = fca.loan_key
    WHERE fca.outcome_code = 'CONTACTED_PTP'
      AND fca.ptp_kept_flag IS FALSE
      AND fca.ptp_due_date <= sp.snapshot_date
    GROUP BY sp.loan_key, sp.loan_id, sp.snapshot_date_key, sp.snapshot_date

    UNION ALL

    -- EWS-006: Growing overdue balance compared to prior snapshot
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-006' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'Medium' AS severity,
        'Growing overdue balance: Overdue amount increased over prior snapshot' AS reason_summary,
        jsonb_build_object(
            'prev_overdue', COALESCE(sp.prev_overdue, 0),
            'curr_overdue', sp.curr_overdue,
            'overdue_increase', sp.curr_overdue - COALESCE(sp.prev_overdue, 0)
        ) AS evidence_json
    FROM snap_paired sp
    WHERE sp.curr_overdue > COALESCE(sp.prev_overdue, 0)
      AND sp.curr_overdue > 0

    UNION ALL

    -- EWS-007: Contactability concern (>=2 contact attempts with NO_ANSWER/WRONG_NUMBER)
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-007' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'Low' AS severity,
        'Contactability concern: Multiple outreach attempts without customer contact' AS reason_summary,
        jsonb_build_object(
            'unsuccessful_attempts', COUNT(*),
            'channels_tried', ARRAY_AGG(DISTINCT fca.contact_channel)
        ) AS evidence_json
    FROM snap_paired sp
    JOIN mart.fact_collection_activity fca ON sp.loan_key = fca.loan_key
    WHERE fca.outcome_code IN ('NO_ANSWER', 'WRONG_NUMBER')
      AND fca.activity_date <= sp.snapshot_date
    GROUP BY sp.loan_key, sp.loan_id, sp.snapshot_date_key, sp.snapshot_date
    HAVING COUNT(*) >= 2

    UNION ALL

    -- EWS-008: Data-quality hold (overdue > 0 but DPD = 0, or DPD > 0 with overdue = 0)
    SELECT
        sp.loan_key,
        sp.loan_id,
        'EWS-008' AS rule_id,
        sp.snapshot_date_key,
        sp.snapshot_date,
        'Data-Quality-Hold' AS severity,
        'Data conflict: DPD and overdue balance mismatch — hold behavioural action' AS reason_summary,
        jsonb_build_object(
            'curr_dpd', sp.curr_dpd,
            'curr_overdue', sp.curr_overdue
        ) AS evidence_json
    FROM snap_paired sp
    WHERE (sp.curr_dpd > 0 AND sp.curr_overdue = 0)
       OR (sp.curr_dpd = 0 AND sp.curr_overdue > 0)
)
INSERT INTO mart.fact_ews_alert (
    alert_id, loan_key, loan_id, rule_id, rule_version,
    trigger_date_key, trigger_date, severity, reason_summary,
    evidence_json, disposition_status, data_batch_id
)
SELECT
    'ALT_' || TO_CHAR(ca.trigger_date, 'YYYYMMDD') || '_' || ca.rule_id || '_' || ca.loan_id AS alert_id,
    ca.loan_key,
    ca.loan_id,
    ca.rule_id,
    'v1.0' AS rule_version,
    ca.trigger_date_key,
    ca.trigger_date,
    ca.severity,
    ca.reason_summary,
    ca.evidence_json,
    'OPEN' AS disposition_status,
    lb.batch_id
FROM candidate_alerts ca
CROSS JOIN latest_batch lb
WHERE NOT EXISTS (
    -- Cooldown control: suppress duplicate open/recent alert for same loan + rule within 15 days
    SELECT 1
    FROM mart.fact_ews_alert existing
    WHERE existing.loan_id = ca.loan_id
      AND existing.rule_id = ca.rule_id
      AND existing.trigger_date >= ca.trigger_date - INTERVAL '15 days'
)
ON CONFLICT (alert_id) DO NOTHING;

-- Summary of Generated EWS Alerts by Rule & Severity
SELECT
    rule_id,
    severity,
    COUNT(*) AS alert_count,
    ROUND(SUM(s.outstanding_principal) / 100000.0, 2) AS exposed_principal_lakhs
FROM mart.fact_ews_alert a
JOIN mart.vw_latest_loan_snapshot s ON a.loan_id = s.loan_id
GROUP BY rule_id, severity
ORDER BY rule_id;