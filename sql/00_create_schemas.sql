-- ============================================================================
-- File: sql/00_create_schemas.sql
-- Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
-- Purpose: Create governed schemas (raw, staging, mart, audit) in crewis_db
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS raw;
COMMENT ON SCHEMA raw IS 'Landing zone for raw synthetic/LMS/payment source extracts with batch lineage';

CREATE SCHEMA IF NOT EXISTS staging;
COMMENT ON SCHEMA staging IS 'Validated and standardised staging layer prior to warehouse load';

CREATE SCHEMA IF NOT EXISTS mart;
COMMENT ON SCHEMA mart IS 'Curated star schema, KPI views, EWS alerts and risk scores for Power BI & App';

CREATE SCHEMA IF NOT EXISTS audit;
COMMENT ON SCHEMA audit IS 'Operational audit logs, data quality results, reconciliation and alert history';

-- Verify schemas created
SELECT schema_name
FROM information_schema.schemata
WHERE schema_name IN ('raw', 'staging', 'mart', 'audit')
ORDER BY schema_name;