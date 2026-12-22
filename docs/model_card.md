# Model Card - CR-EWIS 30-Day Forward Delinquency Risk Model (`PD_BASELINE_LR_v1.0_SYNTH`)

> **MANDATORY GOVERNANCE NOTICE:** This model is trained and evaluated exclusively on **100% synthetic, tokenised portfolio records** (`DATA_MODE=SYNTHETIC_ONLY`). It is a **decision-support prioritisation tool only** and must never be used to autonomously approve/reject credit, declare regulatory Fraud/Red Flagged Accounts (RFA), or override core LMS NPA classification.

---

## 1. Model Overview
- **Model Identifier:** `PD_BASELINE_LR_v1.0_SYNTH`
- **Challenger Artifact:** `HistGradientBoostingClassifier` (stored in `deployment/models/`)
- **Algorithm:** Calibrated Logistic Regression (`CalibratedClassifierCV`, sigmoid calibration) with median imputation, standard scaling, and one-hot encoding
- **Prediction Unit & Horizon:** Loan account (`loan_id`) at score date (`score_date`), estimating probability of reaching **`>= 30 DPD` within the next 30 calendar days**
- **Eligibility Gate (`UAT-009`):**
  - **Eligible:** `account_status IN ('ACTIVE', 'RESTRUCTURED')` AND `dpd < 30` at score date
  - **Excluded:** Accounts already `>= 30 DPD` or `CLOSED` receive `risk_probability = NULL` with explicit exclusion reason logged in `mart.fact_risk_score`

---

## 2. Training, Features & Validation Benchmark
- **Dataset Scope:** `BATCH_SYNTH_20261218_01` (`1,000` tokenised customers `CUST_XXXXXX`, `1,231` retail loans across `PL_STD`, `CD_INS`, `SBL_WC`)
- **Primary Features:** Current `dpd`, `overdue_amount`, `overdue_change_30d`, `bounce_count_60d`, `partial_count_90d`, `payment_ratio_3m`, `months_on_book`, `sanctioned_amount`, `interest_rate_pa`, `product_code`, `acquisition_channel`
- **Restricted / Excluded Attributes:** Zero direct PII (names, PAN, Aadhaar, phone numbers) and no protected demographic attributes used as model inputs
- **Out-of-Time / Synthetic Benchmark Metrics (`deployment/model_eval_report.json`):**
  - **ROC-AUC:** `0.5714`
  - **PR-AUC (Average Precision):** `0.6927`
  - **KS Statistic:** `0.3571`
  - **Brier Score:** `0.5207`

---

## 3. Explainability, Guardrails & Monitoring
- **Reason Codes (`BR-015`):** Top local risk contributors are stored in `mart.fact_risk_score.top_reason_codes` and displayed alongside rule-based EWS triggers (`EWS-001` to `EWS-008`) as directional indicators-never as causal proof.
- **Human-in-the-Loop Mandate:** All collection outreach, restructuring offers, or watchlist escalations require authorised Credit Risk / Collections reviewer sign-off (`audit.ews_disposition_history`).
- **Ongoing Drift & Governance Controls:**
  - Monthly monitoring of score distribution (PSI), calibration Brier drift, missingness, and segment parity across `product_code`, `region`, and `age_band`.
  - Any production deployment on real borrower data requires independent Model Risk validation, Legal/DPDP DPIA sign-off, and RBI Digital Lending / IT Governance compliance review.