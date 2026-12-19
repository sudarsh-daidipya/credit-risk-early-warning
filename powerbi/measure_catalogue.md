# CR-EWIS Power BI Semantic Model & DAX Measure Catalogue

> **Synthetic Data & Governance Disclaimer:**  
> Connected to local PostgreSQL 19 (`crewis_db`) containing **100% synthetic demonstration data**. Direct PII is excluded (`customer_token` only).

---

## 1. PostgreSQL 19 Connection Settings (Power BI Desktop)

1. Open **Power BI Desktop** -> **Get Data** -> **Database** -> **PostgreSQL database**.
2. **Server:** `localhost:5432`
3. **Database:** `crewis_db`
4. **Data Connectivity mode:** `Import` (recommended for fast local DAX & time intelligence).
5. **Credentials:** Select **Database** tab -> User name: `postgres`, Password: `<your_postgres_password>`.
6. **Navigator Selection (Select these tables/views):**
   - Dimensions: `mart.dim_date`, `mart.dim_branch`, `mart.dim_product`, `mart.dim_customer`, `mart.dim_loan`, `mart.dim_agent`
   - Facts: `mart.fact_loan_snapshot`, `mart.fact_repayment_schedule`, `mart.fact_payment`, `mart.fact_collection_activity`, `mart.fact_ews_alert`, `mart.fact_risk_score`
   - Governance: `audit.dq_check_log`, `audit.etl_batch_log`

---

## 2. Star Schema Relationships (Model View)

Configure **Single-Direction (`1:*`)** relationships from dimensions to facts:
- `dim_date[date_key]` -> `fact_loan_snapshot[snapshot_date_key]` (Active)
- `dim_loan[loan_key]` -> `fact_loan_snapshot[loan_key]`
- `dim_customer[customer_key]` -> `fact_loan_snapshot[customer_key]`
- `dim_product[product_key]` -> `fact_loan_snapshot[product_key]`
- `dim_branch[branch_key]` -> `fact_loan_snapshot[branch_key]`
- `dim_loan[loan_key]` -> `fact_ews_alert[loan_key]`
- `dim_loan[loan_key]` -> `fact_risk_score[loan_key]`
- `dim_loan[loan_key]` -> `fact_payment[loan_key]`
- `dim_loan[loan_key]` -> `fact_repayment_schedule[loan_key]`

---

## 3. Core DAX Measures (`_Measures` Table)

Create an empty table (`Home -> Enter Data -> Name: _Measures`) and add these measures:

```dax
// 1. As-Of Snapshot Date
Latest Snapshot Date := MAX ( fact_loan_snapshot[snapshot_date] )

// 2. Total Loans (at Selected As-Of Date)
Total Loans :=
CALCULATE (
    DISTINCTCOUNT ( fact_loan_snapshot[loan_id] ),
    fact_loan_snapshot[snapshot_date] = [Latest Snapshot Date]
)

// 3. Portfolio Outstanding Principal (INR)
Portfolio Outstanding :=
CALCULATE (
    SUM ( fact_loan_snapshot[outstanding_principal] ),
    fact_loan_snapshot[snapshot_date] = [Latest Snapshot Date]
)

// 4. Total Overdue Amount (INR)
Total Overdue :=
CALCULATE (
    SUM ( fact_loan_snapshot[overdue_amount] ),
    fact_loan_snapshot[snapshot_date] = [Latest Snapshot Date]
)

// 5. PAR 30+ Exposure & Ratio
PAR 30 Exposure :=
CALCULATE (
    [Portfolio Outstanding],
    fact_loan_snapshot[dpd] >= 30
)

PAR 30 % :=
DIVIDE ( [PAR 30 Exposure], [Portfolio Outstanding], 0 )

// 6. PAR 90+ Exposure & Ratio
PAR 90 Exposure :=
CALCULATE (
    [Portfolio Outstanding],
    fact_loan_snapshot[dpd] >= 90
)

PAR 90 % :=
DIVIDE ( [PAR 90 Exposure], [Portfolio Outstanding], 0 )

// 7. Collection Efficiency %
Eligible Collections :=
CALCULATE (
    SUM ( fact_payment[payment_amount] ),
    fact_payment[payment_status] IN { "SUCCESS", "PARTIAL" }
)

Contractual Amount Due :=
CALCULATE (
    SUM ( fact_repayment_schedule[total_due] ),
    fact_repayment_schedule[schedule_status] <> "UPCOMING"
)

Collection Efficiency % :=
DIVIDE ( [Eligible Collections], [Contractual Amount Due], 0 )

// 8. Bounce Rate %
Bounced Attempts :=
CALCULATE (
    COUNTROWS ( fact_payment ),
    fact_payment[payment_status] IN { "FAILED", "BOUNCED" }
)

Bounce Rate % :=
DIVIDE ( [Bounced Attempts], COUNTROWS ( fact_payment ), 0 )

// 9. Open EWS Alerts
Open EWS Alerts :=
CALCULATE (
    COUNTROWS ( fact_ews_alert ),
    fact_ews_alert[disposition_status] IN { "OPEN", "IN_REVIEW" }
)

// 10. High / Very High PD Accounts
High Risk PD Loans :=
CALCULATE (
    DISTINCTCOUNT ( fact_risk_score[loan_id] ),
    fact_risk_score[risk_band] IN { "High", "Very High" }
)