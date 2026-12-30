-- ============================================================================
-- Migration: 0001_crewis_saas_schema.sql
-- Project:   CR-EWIS v2.0 (analytics.sudarsh) - Neon Serverless PostgreSQL
-- Purpose:   Persistent multi-tenant SaaS store replacing local JSON file
--            (tenants, RBAC users, payment requests, alert dispositions,
--             persistent login rate limits, data deletion tickets).
-- Safety:    Idempotent (CREATE TABLE/INDEX IF NOT EXISTS). Zero PII defaults.
-- ============================================================================

CREATE TABLE IF NOT EXISTS crewis_tenants (
    org_id VARCHAR(32) PRIMARY KEY,
    org_name VARCHAR(160) NOT NULL,
    desk_title VARCHAR(200) NOT NULL,
    admin_name VARCHAR(120) NOT NULL,
    admin_email VARCHAR(160) NOT NULL UNIQUE,
    admin_phone VARCHAR(20) NOT NULL DEFAULT '',
    status VARCHAR(40) NOT NULL DEFAULT 'PENDING_PAYMENT_VERIFICATION',
    plan_code VARCHAR(20) NOT NULL DEFAULT 'LITE',
    plan_name VARCHAR(80) NOT NULL DEFAULT 'Lite Plan',
    plan_expires_at VARCHAR(40) NOT NULL DEFAULT '',
    purchased_seats INTEGER NOT NULL DEFAULT 1,
    additional_seats INTEGER NOT NULL DEFAULT 0,
    total_billed_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    base_amount_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    gst_amount_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    payment_ref VARCHAR(120) NOT NULL DEFAULT 'PENDING_RAZORPAY',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS crewis_users (
    user_id VARCHAR(32) PRIMARY KEY,
    org_id VARCHAR(32) NOT NULL REFERENCES crewis_tenants(org_id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    email VARCHAR(160) NOT NULL UNIQUE,
    phone VARCHAR(20) NOT NULL DEFAULT '',
    telegram_chat_id VARCHAR(64) NOT NULL DEFAULT '',
    password_hash VARCHAR(256) NOT NULL,
    role VARCHAR(40) NOT NULL DEFAULT 'Analyst',
    status VARCHAR(20) NOT NULL DEFAULT 'Active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_crewis_users_org_id ON crewis_users(org_id);
CREATE INDEX IF NOT EXISTS ix_crewis_users_phone ON crewis_users(phone) WHERE phone <> '';

CREATE TABLE IF NOT EXISTS crewis_payment_requests (
    request_id VARCHAR(32) PRIMARY KEY,
    org_id VARCHAR(32) NOT NULL REFERENCES crewis_tenants(org_id) ON DELETE CASCADE,
    org_name VARCHAR(160) NOT NULL,
    admin_email VARCHAR(160) NOT NULL,
    request_type VARCHAR(40) NOT NULL,
    plan_code VARCHAR(20) NOT NULL DEFAULT '',
    gateway VARCHAR(32) NOT NULL DEFAULT 'MANUAL',
    payment_link_id VARCHAR(80) NOT NULL DEFAULT '',
    seats_added INTEGER NOT NULL DEFAULT 0,
    base_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    gst_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    amount_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    payment_ref VARCHAR(120) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_crewis_payments_org_status ON crewis_payment_requests(org_id, status);
CREATE INDEX IF NOT EXISTS ix_crewis_payments_ref ON crewis_payment_requests(payment_ref);

CREATE TABLE IF NOT EXISTS crewis_alert_dispositions (
    id BIGSERIAL PRIMARY KEY,
    org_id VARCHAR(32) NOT NULL,
    alert_id VARCHAR(80) NOT NULL,
    old_status VARCHAR(32) NOT NULL DEFAULT 'OPEN',
    new_status VARCHAR(32) NOT NULL,
    reviewer VARCHAR(160) NOT NULL,
    notes VARCHAR(1000) NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_crewis_org_alert UNIQUE (org_id, alert_id)
);

CREATE TABLE IF NOT EXISTS crewis_login_rate_limits (
    key_hash VARCHAR(64) PRIMARY KEY,
    attempts INTEGER NOT NULL DEFAULT 0,
    window_started_at DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    locked_until DOUBLE PRECISION NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS crewis_erasure_requests (
    ticket_id VARCHAR(32) PRIMARY KEY,
    org_id VARCHAR(32) NOT NULL,
    subject_token VARCHAR(120) NOT NULL,
    reason VARCHAR(500) NOT NULL DEFAULT '',
    status VARCHAR(32) NOT NULL DEFAULT 'LOGGED',
    requested_by VARCHAR(160) NOT NULL DEFAULT 'demo',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS crewis_used_challenges (
    nonce_hash VARCHAR(64) PRIMARY KEY,
    expires_at DOUBLE PRECISION NOT NULL
);
