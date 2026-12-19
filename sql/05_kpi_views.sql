-- ============================================================================
-- File: sql/05_kpi_views.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Curated KPI & Portfolio Views in `mart` for Power BI & Web Portal
-- ============================================================================

-- 1. Latest Snapshot Helper View
CREATE OR REPLACE VIEW mart.vw_latest_loan_snapshot AS
WITH ranked AS (
    SELECT
        s.*,
        ROW_NUMBER() OVER (PARTITION BY s.loan_id ORDER BY s.snapshot_date DESC) AS rn
    FROM mart.fact_loan_snapshot s
)
SELECT *
FROM ranked
WHERE rn = 1;

-- 2. Executive Portfolio & PAR Summary View (by As-Of Date, Product, Region, Channel)
CREATE OR REPLACE VIEW mart.vw_portfolio_kpi_summary AS
SELECT
    s.snapshot_date,
    p.product_family,
    p.product_name,
    b.region,
    b.branch_name,
    l.acquisition_channel,
    COUNT(DISTINCT s.loan_id) AS total_accounts,
    COUNT(DISTINCT s.loan_id) FILTER (WHERE s.account_status IN ('ACTIVE', 'RESTRUCTURED')) AS active_accounts,
    SUM(s.outstanding_principal) AS total_outstanding_principal,
    SUM(s.overdue_amount) AS total_overdue_amount,
    SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 1) AS par_1_plus_exposure,
    SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 30) AS par_30_exposure,
    SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 90) AS par_90_exposure,
    ROUND(
        100.0 * COALESCE(SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 30), 0)
        / NULLIF(SUM(s.outstanding_principal), 0),
        2
    ) AS par_30_pct,
    ROUND(
        100.0 * COALESCE(SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 90), 0)
        / NULLIF(SUM(s.outstanding_principal), 0),
        2
    ) AS par_90_pct
FROM mart.fact_loan_snapshot s
JOIN mart.dim_loan l ON s.loan_key = l.loan_key
JOIN mart.dim_product p ON s.product_key = p.product_key
JOIN mart.dim_branch b ON s.branch_key = b.branch_key
GROUP BY
    s.snapshot_date,
    p.product_family,
    p.product_name,
    b.region,
    b.branch_name,
    l.acquisition_channel;

-- 3. Delinquency Bucket Distribution View
CREATE OR REPLACE VIEW mart.vw_delinquency_buckets AS
SELECT
    s.snapshot_date,
    p.product_family,
    b.region,
    s.dpd_bucket,
    CASE s.dpd_bucket
        WHEN 'Current' THEN 1
        WHEN '01-30'   THEN 2
        WHEN '31-60'   THEN 3
        WHEN '61-90'   THEN 4
        ELSE 5
    END AS bucket_sort_order,
    COUNT(DISTINCT s.loan_id) AS account_count,
    SUM(s.outstanding_principal) AS outstanding_principal,
    SUM(s.overdue_amount) AS overdue_amount
FROM mart.fact_loan_snapshot s
JOIN mart.dim_product p ON s.product_key = p.product_key
JOIN mart.dim_branch b ON s.branch_key = b.branch_key
GROUP BY s.snapshot_date, p.product_family, b.region, s.dpd_bucket;

-- 4. Origination Vintage PAR 30 View
CREATE OR REPLACE VIEW mart.vw_vintage_par AS
SELECT
    TO_CHAR(l.origination_date, 'YYYY-MM') AS origination_vintage,
    s.snapshot_date,
    s.months_on_book,
    p.product_family,
    COUNT(DISTINCT s.loan_id) AS total_loans,
    SUM(l.sanctioned_amount) AS total_disbursed,
    SUM(s.outstanding_principal) AS outstanding_principal,
    SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 30) AS par_30_exposure,
    ROUND(
        100.0 * COALESCE(SUM(s.outstanding_principal) FILTER (WHERE s.dpd >= 30), 0)
        / NULLIF(SUM(s.outstanding_principal), 0),
        2
    ) AS vintage_par_30_pct
FROM mart.fact_loan_snapshot s
JOIN mart.dim_loan l ON s.loan_key = l.loan_key
JOIN mart.dim_product p ON s.product_key = p.product_key
GROUP BY
    TO_CHAR(l.origination_date, 'YYYY-MM'),
    s.snapshot_date,
    s.months_on_book,
    p.product_family;

-- 5. Collections & Bounce Performance View
CREATE OR REPLACE VIEW mart.vw_collections_performance AS
SELECT
    DATE_TRUNC('month', f.due_date)::DATE AS due_month,
    p.product_family,
    b.region,
    COUNT(*) AS total_instalments_due,
    SUM(f.total_due) AS total_amount_due,
    SUM(f.amount_paid) AS total_amount_collected,
    ROUND(100.0 * SUM(f.amount_paid) / NULLIF(SUM(f.total_due), 0), 2) AS collection_efficiency_pct,
    COUNT(*) FILTER (WHERE f.schedule_status = 'PAID') AS paid_count,
    COUNT(*) FILTER (WHERE f.schedule_status = 'PARTIAL') AS partial_count,
    COUNT(*) FILTER (WHERE f.schedule_status = 'OVERDUE') AS overdue_count
FROM mart.fact_repayment_schedule f
JOIN mart.dim_loan l ON f.loan_key = l.loan_key
JOIN mart.dim_product p ON l.product_key = p.product_key
JOIN mart.dim_branch b ON l.branch_key = b.branch_key
WHERE f.schedule_status <> 'UPCOMING'
GROUP BY DATE_TRUNC('month', f.due_date)::DATE, p.product_family, b.region;

-- Quick Sanity Query on Latest Snapshot Portfolio KPIs
SELECT
    snapshot_date,
    SUM(total_accounts) AS total_loans,
    ROUND(SUM(total_outstanding_principal) / 10000000.0, 2) AS outstanding_cr,
    ROUND(SUM(total_overdue_amount) / 100000.0, 2) AS overdue_lakhs,
    ROUND(100.0 * SUM(par_30_exposure) / NULLIF(SUM(total_outstanding_principal), 0), 2) AS portfolio_par30_pct,
    ROUND(100.0 * SUM(par_90_exposure) / NULLIF(SUM(total_outstanding_principal), 0), 2) AS portfolio_par90_pct
FROM mart.vw_portfolio_kpi_summary
GROUP BY snapshot_date
ORDER BY snapshot_date;