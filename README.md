# CR-EWIS - Credit Risk, Loan Portfolio & Early Warning Intelligence System

> **Disclaimer (Synthetic Data & Decision Support Notice):**
> This repository and demonstration environment use **100% synthetic, non-identifiable data** created purely for portfolio analytics and architectural demonstration. CR-EWIS is a decision-support analytics platform; it does **not** autonomously approve/reject credit, classify fraud or Red Flagged Accounts (RFA), replace core Loan Management Systems (LMS), or serve as a certified regulatory compliance or credit bureau engine.

---

## 1. Overview & Business Objectives

**CR-EWIS** is an end-to-end, modular analytics and risk intelligence solution designed for Indian Banks, NBFCs, and Digital Lenders. It consolidates loan accounts, repayment schedules, payment transactions, and collection activities into a governed **PostgreSQL 19** data warehouse, surfacing insights via **Power BI Desktop** and a **FastAPI / Streamlit** operational portal.

### Core Capabilities
- **Standardised Portfolio & Delinquency Monitoring:** Single source of truth for Outstanding Principal, Overdue Amount, Days Past Due (DPD), PAR 30/90, Cure Rate, and Roll-Forward Rate.
- **Rule-Based Early Warning System (EWS):** Transparent, configurable rules (`EWS-001` to `EWS-008`) with cooldown controls, reason codes, and audit-logged analyst dispositions.
- **Predictive Repayment Risk Scoring (PD Model):** Time-validated baseline (Logistic Regression) and challenger (Gradient Boosted Trees) models estimating 30-day forward `30+ DPD` transition probability with calibration and explainability.
- **Governance & Reconciliation:** Automated data quality checks, batch lineage, Row-Level Security (RLS), and source-to-mart reconciliation controls.

---

## 2. System Architecture & Tech Stack

```text
[Synthetic / LMS / Payment / Collections Feeds]
                      │
                      ▼
        ┌──────────────────────────┐
        │   PostgreSQL 19 (5432)   │
        │  ┌────────────────────┐  │
        │  │ raw     (Landing)  │  │
        │  │ staging (Validated)│  │
        │  │ mart    (Star)     │  │
        │  │ audit   (Logs)     │  │
        │  └────────────────────┘  │
        └────────────┬─────────────┘
                     │
       ┌─────────────┴─────────────┐
       ▼                           ▼
┌────────────────┐       ┌──────────────────┐
│ Python 3.15    │       │ Power BI Desktop │
│ ETL, EWS Rules │       │ 7-Page Semantic  │
│ & ML Pipeline  │       │ Model & RLS      │
└───────┬────────┘       └──────────────────┘
        │
        ▼
┌────────────────┐
│ FastAPI /      │
│ Streamlit App  │
└────────────────┘

# Synthetic Dataset Disclaimer (CR-EWIS)

- **100% Fictional Data:** All CSV files in this directory (`customers.csv`, `loans.csv`, `repayment_schedule.csv`, `payments.csv`, `collection_activities.csv`, `loan_snapshots.csv`) are algorithmically generated using `python/generate_synthetic_data.py` (`SEED = 42`).
- **Data Minimisation:** No real customer names, Aadhaar/PAN numbers, phone numbers, email addresses, or bank account identifiers exist in these records. All entities use pseudonymous keys (`CUST_000001`, `LN_0000001`).
- **Intended Use:** Strictly for analytics architecture demonstration, SQL/Power BI development, and rule/model prototyping. Do not interpret synthetic ratios as real-world lender benchmarks.