-- ============================================================================
-- File: sql/02_create_facts.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Create Fact Tables in `mart` and Governance/Audit Tables in `audit`
-- ============================================================================

-- ============================================================================
-- PART A: AUDIT & GOVERNANCE TABLES (`audit` schema)
-- ============================================================================

-- 1. ETL Batch Lineage & Control Log
CREATE TABLE IF NOT EXISTS audit.etl_batch_log (
    batch_id            VARCHAR(40) PRIMARY KEY,
    source_system       VARCHAR(40) NOT NULL,         -- SYNTHETIC_GEN, LMS, PAYMENTS, COLLECTIONS
    batch_date          DATE NOT NULL,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at        TIMESTAMPTZ,
    status              VARCHAR(20) NOT NULL CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED', 'QUARANTINED')),
    raw_row_count       INTEGER NOT NULL DEFAULT 0,
    mart_row_count      INTEGER NOT NULL DEFAULT 0,
    is_certified        BOOLEAN NOT NULL DEFAULT FALSE,
    notes               TEXT
);

-- 2. Data Quality & Reconciliation Log
CREATE TABLE IF NOT EXISTS audit.dq_check_log (
    dq_log_id           SERIAL PRIMARY KEY,
    batch_id            VARCHAR(40) NOT NULL REFERENCES audit.etl_batch_log(batch_id),
    table_name          VARCHAR(60) NOT NULL,
    rule_name           VARCHAR(80) NOT NULL,
    severity            VARCHAR(15) NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'INFO')),
    records_checked     INTEGER NOT NULL,
    records_failed      INTEGER NOT NULL,
    pass_rate_pct       NUMERIC(6,2) NOT NULL,
    passed              BOOLEAN NOT NULL,
    checked_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- PART B: STAR SCHEMA FACT TABLES (`mart` schema)
-- ============================================================================

-- 1. fact_loan_snapshot (Grain: 1 row per loan_id per snapshot_date)
CREATE TABLE IF NOT EXISTS mart.fact_loan_snapshot (
    snapshot_id             BIGSERIAL PRIMARY KEY,
    loan_key                INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id                 VARCHAR(32) NOT NULL,
    customer_key            INTEGER NOT NULL REFERENCES mart.dim_customer(customer_key),
    product_key             INTEGER NOT NULL REFERENCES mart.dim_product(product_key),
    branch_key              INTEGER NOT NULL REFERENCES mart.dim_branch(branch_key),
    snapshot_date_key       INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    snapshot_date           DATE NOT NULL,
    dpd                     INTEGER NOT NULL CHECK (dpd >= 0),
    dpd_bucket              VARCHAR(15) NOT NULL,     -- Current, 01-30, 31-60, 61-90, 90+
    outstanding_principal   NUMERIC(18,2) NOT NULL CHECK (outstanding_principal >= 0),
    overdue_amount          NUMERIC(18,2) NOT NULL CHECK (overdue_amount >= 0),
    account_status          VARCHAR(20) NOT NULL,     -- ACTIVE, CLOSED, SETTLED, WRITTEN_OFF, RESTRUCTURED
    months_on_book          SMALLINT NOT NULL CHECK (months_on_book >= 0),
    data_batch_id           VARCHAR(40) NOT NULL,
    loaded_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_loan_snapshot UNIQUE (loan_id, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_fls_snap_date   ON mart.fact_loan_snapshot(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_fls_dpd_bucket  ON mart.fact_loan_snapshot(dpd_bucket);
CREATE INDEX IF NOT EXISTS idx_fls_product_key ON mart.fact_loan_snapshot(product_key);
CREATE INDEX IF NOT EXISTS idx_fls_branch_key  ON mart.fact_loan_snapshot(branch_key);

-- 2. fact_repayment_schedule (Grain: 1 row per loan_id + instalment_no + schedule_version)
CREATE TABLE IF NOT EXISTS mart.fact_repayment_schedule (
    schedule_id         BIGSERIAL PRIMARY KEY,
    loan_key            INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id             VARCHAR(32) NOT NULL,
    instalment_no       SMALLINT NOT NULL CHECK (instalment_no > 0),
    schedule_version    SMALLINT NOT NULL DEFAULT 1,
    due_date_key        INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    due_date            DATE NOT NULL,
    principal_due       NUMERIC(18,2) NOT NULL CHECK (principal_due >= 0),
    interest_due        NUMERIC(18,2) NOT NULL CHECK (interest_due >= 0),
    fees_due            NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (fees_due >= 0),
    total_due           NUMERIC(18,2) NOT NULL CHECK (total_due >= 0),
    amount_paid         NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
    schedule_status     VARCHAR(20) NOT NULL,         -- UPCOMING, PAID, PARTIAL, OVERDUE, WAIVED
    data_batch_id       VARCHAR(40) NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_repayment_schedule UNIQUE (loan_id, instalment_no, schedule_version)
);

CREATE INDEX IF NOT EXISTS idx_frs_loan_id  ON mart.fact_repayment_schedule(loan_id);
CREATE INDEX IF NOT EXISTS idx_frs_due_date ON mart.fact_repayment_schedule(due_date);

-- 3. fact_payment (Grain: 1 row per payment_txn_id)
CREATE TABLE IF NOT EXISTS mart.fact_payment (
    payment_key         BIGSERIAL PRIMARY KEY,
    payment_txn_id      VARCHAR(40) NOT NULL UNIQUE,
    loan_key            INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id             VARCHAR(32) NOT NULL,
    payment_date_key    INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    payment_date        DATE NOT NULL,
    due_date            DATE,
    payment_amount      NUMERIC(18,2) NOT NULL CHECK (payment_amount >= 0),
    payment_mode        VARCHAR(25) NOT NULL,         -- NACH, UPI_AUTOPAY, NEFT, IMPS, CASH, CHEQUE
    payment_status      VARCHAR(20) NOT NULL,         -- SUCCESS, FAILED, BOUNCED, PENDING, REVERSED, PARTIAL
    bounce_reason_code  VARCHAR(30),                  -- INSUFFICIENT_FUNDS, TECH_DECLINE, MANDATE_EXPIRED, NULL
    reversal_of_txn_id  VARCHAR(40),
    data_batch_id       VARCHAR(40) NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fp_loan_id      ON mart.fact_payment(loan_id);
CREATE INDEX IF NOT EXISTS idx_fp_payment_date ON mart.fact_payment(payment_date);
CREATE INDEX IF NOT EXISTS idx_fp_status       ON mart.fact_payment(payment_status);

-- 4. fact_collection_activity (Grain: 1 row per activity_id)
CREATE TABLE IF NOT EXISTS mart.fact_collection_activity (
    collection_key      BIGSERIAL PRIMARY KEY,
    activity_id         VARCHAR(40) NOT NULL UNIQUE,
    loan_key            INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id             VARCHAR(32) NOT NULL,
    agent_key           INTEGER NOT NULL REFERENCES mart.dim_agent(agent_key),
    activity_date_key   INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    activity_date       DATE NOT NULL,
    contact_channel     VARCHAR(25) NOT NULL,         -- SMS, WHATSAPP, IVR, CALL, FIELD_VISIT
    outcome_code        VARCHAR(30) NOT NULL,         -- CONTACTED_PTP, CONTACTED_NO_PTP, NO_ANSWER, WRONG_NUMBER, PAID
    ptp_amount          NUMERIC(18,2) CHECK (ptp_amount >= 0),
    ptp_due_date        DATE,
    ptp_kept_flag       BOOLEAN,
    data_batch_id       VARCHAR(40) NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fca_loan_id       ON mart.fact_collection_activity(loan_id);
CREATE INDEX IF NOT EXISTS idx_fca_activity_date ON mart.fact_collection_activity(activity_date);

-- 5. fact_ews_alert (Grain: 1 row per alert_id — Decision-Support Indicator Only)
CREATE TABLE IF NOT EXISTS mart.fact_ews_alert (
    alert_key           BIGSERIAL PRIMARY KEY,
    alert_id            VARCHAR(40) NOT NULL UNIQUE,
    loan_key            INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id             VARCHAR(32) NOT NULL,
    rule_id             VARCHAR(20) NOT NULL,         -- EWS-001 .. EWS-008
    rule_version        VARCHAR(15) NOT NULL DEFAULT 'v1.0',
    trigger_date_key    INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    trigger_date        DATE NOT NULL,
    severity            VARCHAR(20) NOT NULL,         -- High, Medium, Low, Data-Quality-Hold
    reason_summary      VARCHAR(200) NOT NULL,
    evidence_json       JSONB,                        -- Supporting txn_ids, snapshot values
    disposition_status  VARCHAR(30) NOT NULL DEFAULT 'OPEN', -- OPEN, IN_REVIEW, ACTIONED, FALSE_POSITIVE, CLOSED
    assigned_reviewer   VARCHAR(60),
    reviewed_at         TIMESTAMPTZ,
    reviewer_notes      TEXT,
    data_batch_id       VARCHAR(40) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fews_loan_id      ON mart.fact_ews_alert(loan_id);
CREATE INDEX IF NOT EXISTS idx_fews_trigger_date ON mart.fact_ews_alert(trigger_date);
CREATE INDEX IF NOT EXISTS idx_fews_status       ON mart.fact_ews_alert(disposition_status);

-- 6. Audit History for EWS Dispositions (`audit` schema)
CREATE TABLE IF NOT EXISTS audit.ews_disposition_history (
    history_id          BIGSERIAL PRIMARY KEY,
    alert_id            VARCHAR(40) NOT NULL REFERENCES mart.fact_ews_alert(alert_id),
    old_status          VARCHAR(30) NOT NULL,
    new_status          VARCHAR(30) NOT NULL,
    changed_by          VARCHAR(60) NOT NULL,
    change_reason       TEXT,
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. fact_risk_score (Grain: 1 row per loan_id + score_date + model_version)
CREATE TABLE IF NOT EXISTS mart.fact_risk_score (
    score_key           BIGSERIAL PRIMARY KEY,
    loan_key            INTEGER NOT NULL REFERENCES mart.dim_loan(loan_key),
    loan_id             VARCHAR(32) NOT NULL,
    score_date_key      INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    score_date          DATE NOT NULL,
    model_version       VARCHAR(30) NOT NULL,
    target_definition   VARCHAR(80) NOT NULL DEFAULT '30+_DPD_IN_NEXT_30D',
    eligibility_status  VARCHAR(30) NOT NULL DEFAULT 'ELIGIBLE', -- ELIGIBLE, EXCLUDED_ALREADY_30PLUS, EXCLUDED_CLOSED
    risk_probability    NUMERIC(6,4) CHECK (risk_probability >= 0 AND risk_probability <= 1),
    risk_band           VARCHAR(20),                  -- Low, Medium, High, Very High, Not Scored
    top_reason_codes    JSONB,
    feature_snapshot_id VARCHAR(40) NOT NULL,
    is_synthetic_model  BOOLEAN NOT NULL DEFAULT TRUE,
    scored_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_risk_score UNIQUE (loan_id, score_date, model_version)
);

CREATE INDEX IF NOT EXISTS idx_frs_score_date ON mart.fact_risk_score(score_date);

-- ============================================================================
-- Verify all tables across `mart` and `audit`
-- ============================================================================
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_schema IN ('mart', 'audit')
ORDER BY table_schema, table_name;