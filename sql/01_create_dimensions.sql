-- ============================================================================
-- File: sql/01_create_dimensions.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Create Conformed Dimensions in `mart` schema + Date Seed
-- Governance: Strict Data Minimisation (pseudonymous customer_token only; no PII)
-- ============================================================================

-- 1. dim_date (Calendar & Indian Financial Year attributes)
CREATE TABLE IF NOT EXISTS mart.dim_date (
    date_key        INTEGER PRIMARY KEY,          -- Format: YYYYMMDD
    full_date       DATE NOT NULL UNIQUE,
    day_of_week     SMALLINT NOT NULL,            -- 1 (Mon) to 7 (Sun)
    day_name        VARCHAR(12) NOT NULL,
    day_of_month    SMALLINT NOT NULL,
    month_num       SMALLINT NOT NULL,
    month_name      VARCHAR(12) NOT NULL,
    year_month      CHAR(7) NOT NULL,             -- Format: YYYY-MM
    calendar_quarter VARCHAR(6) NOT NULL,           -- Q1..Q4
    calendar_year   SMALLINT NOT NULL,
    financial_year  VARCHAR(9) NOT NULL,          -- Indian FY: e.g., FY2025-26
    is_weekend      BOOLEAN NOT NULL DEFAULT FALSE,
    is_month_end    BOOLEAN NOT NULL DEFAULT FALSE
);

-- 2. dim_branch (Branch, City, State & Region hierarchy)
CREATE TABLE IF NOT EXISTS mart.dim_branch (
    branch_key      SERIAL PRIMARY KEY,
    branch_code     VARCHAR(20) NOT NULL UNIQUE,
    branch_name     VARCHAR(100) NOT NULL,
    city            VARCHAR(60) NOT NULL,
    state_name      VARCHAR(60) NOT NULL,
    region          VARCHAR(30) NOT NULL,         -- North, South, East, West, Central
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. dim_product (Retail Loan Products)
CREATE TABLE IF NOT EXISTS mart.dim_product (
    product_key     SERIAL PRIMARY KEY,
    product_code    VARCHAR(20) NOT NULL UNIQUE,
    product_name    VARCHAR(100) NOT NULL,
    product_family  VARCHAR(50) NOT NULL,         -- Personal Loan, Consumer Durable, Small Business Loan
    secured_flag    BOOLEAN NOT NULL DEFAULT FALSE,
    min_tenor_m     SMALLINT NOT NULL,
    max_tenor_m     SMALLINT NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. dim_customer (Minimised & Tokenised Borrower Attributes - No Direct PII)
CREATE TABLE IF NOT EXISTS mart.dim_customer (
    customer_key        SERIAL PRIMARY KEY,
    customer_token      VARCHAR(32) NOT NULL UNIQUE, -- Pseudonymous token (e.g., CUST_000001)
    age_band            VARCHAR(20) NOT NULL,        -- 21-25, 26-35, 36-45, 46-55, 56+ (Adult 21+ only)
    employment_type     VARCHAR(30) NOT NULL,        -- Salaried, Self-Employed, Small Merchant
    income_band         VARCHAR(30) NOT NULL,        -- <25K, 25K-50K, 50K-1L, >1L
    city_tier           VARCHAR(15) NOT NULL,        -- Tier-1, Tier-2, Tier-3
    bureau_score_band   VARCHAR(20) NOT NULL,        -- <650, 650-699, 700-749, 750+, NTC
    is_synthetic        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. dim_loan (Loan Contract Master Attributes)
CREATE TABLE IF NOT EXISTS mart.dim_loan (
    loan_key            SERIAL PRIMARY KEY,
    loan_id             VARCHAR(32) NOT NULL UNIQUE, -- Synthetic ID (e.g., LN_0000001)
    customer_key        INTEGER NOT NULL REFERENCES mart.dim_customer(customer_key),
    product_key         INTEGER NOT NULL REFERENCES mart.dim_product(product_key),
    branch_key          INTEGER NOT NULL REFERENCES mart.dim_branch(branch_key),
    acquisition_channel VARCHAR(30) NOT NULL,        -- Digital App, DSA, Branch Walk-in, Partner NBFC
    origination_date    DATE NOT NULL,
    maturity_date       DATE NOT NULL,
    sanctioned_amount   NUMERIC(18,2) NOT NULL CHECK (sanctioned_amount > 0),
    interest_rate_pa    NUMERIC(5,2) NOT NULL CHECK (interest_rate_pa >= 0),
    tenor_months        SMALLINT NOT NULL CHECK (tenor_months > 0),
    emi_amount          NUMERIC(18,2) NOT NULL CHECK (emi_amount > 0),
    is_restructured     BOOLEAN NOT NULL DEFAULT FALSE,
    is_synthetic        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dim_loan_customer ON mart.dim_loan(customer_key);
CREATE INDEX IF NOT EXISTS idx_dim_loan_product  ON mart.dim_loan(product_key);
CREATE INDEX IF NOT EXISTS idx_dim_loan_branch   ON mart.dim_loan(branch_key);
CREATE INDEX IF NOT EXISTS idx_dim_loan_orig     ON mart.dim_loan(origination_date);

-- 6. dim_agent (Collections Team / Agency Master)
CREATE TABLE IF NOT EXISTS mart.dim_agent (
    agent_key       SERIAL PRIMARY KEY,
    agent_code      VARCHAR(20) NOT NULL UNIQUE,
    team_name       VARCHAR(50) NOT NULL,         -- Digital Reminder, Tele-Calling, Field Recovery, Legal Escalation
    agency_name     VARCHAR(60) NOT NULL,         -- In-House vs External Partner
    region          VARCHAR(30) NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- Seed dim_date from 2024-01-01 to 2027-12-31
-- ============================================================================
INSERT INTO mart.dim_date (
    date_key, full_date, day_of_week, day_name, day_of_month,
    month_num, month_name, year_month, calendar_quarter,
    calendar_year, financial_year, is_weekend, is_month_end
)
SELECT
    TO_CHAR(d, 'YYYYMMDD')::INTEGER AS date_key,
    d::DATE AS full_date,
    EXTRACT(ISODOW FROM d)::SMALLINT AS day_of_week,
    TO_CHAR(d, 'Dy') AS day_name,
    EXTRACT(DAY FROM d)::SMALLINT AS day_of_month,
    EXTRACT(MONTH FROM d)::SMALLINT AS month_num,
    TO_CHAR(d, 'Mon') AS month_name,
    TO_CHAR(d, 'YYYY-MM') AS year_month,
    'Q' || EXTRACT(QUARTER FROM d)::TEXT AS calendar_quarter,
    EXTRACT(YEAR FROM d)::SMALLINT AS calendar_year,
    CASE
        WHEN EXTRACT(MONTH FROM d) >= 4
            THEN 'FY' || EXTRACT(YEAR FROM d)::TEXT || '-' || RIGHT((EXTRACT(YEAR FROM d) + 1)::TEXT, 2)
        ELSE 'FY' || (EXTRACT(YEAR FROM d) - 1)::TEXT || '-' || RIGHT(EXTRACT(YEAR FROM d)::TEXT, 2)
    END AS financial_year,
    (EXTRACT(ISODOW FROM d) IN (6, 7)) AS is_weekend,
    (d = (DATE_TRUNC('MONTH', d) + INTERVAL '1 month - 1 day')::DATE) AS is_month_end
FROM GENERATE_SERIES('2024-01-01'::DATE, '2027-12-31'::DATE, '1 day'::INTERVAL) AS d
ON CONFLICT (date_key) DO NOTHING;

-- Verify dimension tables & date count
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'mart'
ORDER BY table_name;

SELECT COUNT(*) AS seeded_dates FROM mart.dim_date;