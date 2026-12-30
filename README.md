# CR-EWIS - Credit Risk, Loan Portfolio & Early Warning Intelligence System

> **Disclaimer (Synthetic Data & Decision-Support Notice):**
> This repository and demo environment use **100% synthetic, non-identifiable data** created purely for portfolio analytics and architectural demonstration. CR-EWIS is a decision-support analytics platform; it does **not** autonomously approve/reject credit, classify fraud or Red Flagged Accounts (RFA), replace core Loan Management Systems (LMS), or serve as a certified regulatory compliance or credit bureau engine.

**Version:** `v1.2` (Multi-Tenant SaaS)  
**Owner:** Sudarsh Daidipya  
**Ecosystem Alias:** `analytics.sudarsh` (federated via `kaashverse.manifest.json`)

---

## 1. Overview & Capabilities

**CR-EWIS** is an end-to-end credit-risk analytics, Early Warning Signal (EWS), and multi-tenant Streamlit SaaS platform designed for Indian Banks, NBFCs, and Digital Lenders.

### Core Modules
- **Portfolio & Delinquency Analytics (`01 Executive Portfolio`):** Outstanding Principal, Overdue Amount, Expected Loss, Days Past Due (DPD) buckets (RBI SMA-0/1/2/NPA), PAR 30/90, product/region filters, and Latin-1-safe PDF & HTML Executive Risk Memo exports.
- **Early Warning Workbench (`02 Early Warning Workbench`):** Rule-based alerts (`EWS-001` to `EWS-008`) with explainability strings, Loan-360 view, and tenant-isolated disposition overrides.
- **Predictive PD Scoring & Stress Testing (`03 Predictive PD Scores`):** 30-day forward `30+ DPD` risk scoring (strictly `<30 DPD` eligible per `UAT-009`), calibrated risk bands, and a macro stress-testing simulator.
- **Data Quality & Governance (`04` & `05`):** Automated validation (`UAT-001`..`UAT-010`), 19-point privacy/legal/accessibility checklist, data-deletion request intake, and email opt-out preferences.
- **Multi-Tenant SaaS Control Plane (`06 Admin` & `07 Pricing`):**
  - Isolated tenant workspaces (`org_id`) with RBAC (`Workspace Admin`, `Analyst`, `Manager`, `Auditor`) and enforced seat quotas.
  - Authentication: Email/Phone + PBKDF2-SHA256 password, **Google OAuth/OIDC**, **Telegram Bot OTP** (salted SHA-256, 5-min TTL, 60s cooldown, 5-attempt lockout), and reserved Super Admin login.
  - **BYODB Connector:** Free Demo runs built-in synthetic data in RAM; paid workspaces unlock CSV/Excel upload, **PostgreSQL (`psycopg`)**, **Oracle Thin (`oracledb`)**, and **MS SQL Server (`pymssql`)** with read-only `SELECT` guards.
  - **Billing (Razorpay):** Flat pricing (`GST_RATE_PCT = 0.0` until GSTIN registration; configurable to 18% SAC `998314`):
    - **Test Mode:** ₹50 one-time (7 days, 1 seat)
    - **Lite Plan:** ₹500/month (3 seats, CSV/Excel + PostgreSQL BYODB)
    - **Pro Plan:** ₹1,499/month (11 seats, PostgreSQL + Oracle Thin + MS SQL Server BYODB, custom branding, Telegram OTP RBAC)
    - **Additional Seats:** ₹100 / seat

---

## 2. Architecture & Tech Stack

- **UI / App Runtime:** Streamlit (`>=1.42.0`, tested on `1.68.0`), Python (`3.15.3` in local `.venv`), Plotly, FPDF2, Pandas, NumPy, Scikit-learn
- **Payments & Messaging:** Pure-Python `httpx` clients for Razorpay (Payment Links, Orders, HMAC-SHA256 signature verification) and Telegram Bot API OTP
- **Analytical Warehouse (Local/Optional):** PostgreSQL (`raw`, `staging`, `mart`, `audit` schemas) + SQL scripts (`sql/00`–`06`) + Power BI (`powerbi/Credit_Risk_EWIS.pbix`)
- **Tenant Store:** Atomic thread-safe JSON store (`data/saas_control_plane.json`, overridable via `SAAS_CONTROL_STORE_PATH`)

```text
[Browser / Tenant User]
        │
        ▼
[Streamlit App: app/streamlit_app.py]
  ├── Auth: Email/Phone, Google OIDC, Telegram OTP (app/telegram_otp.py)
  ├── Billing: Plans & Razorpay (app/pricing.py, app/razorpay_client.py)
  ├── Control Plane: Tenants, RBAC, Seats (app/saas_control_plane.py)
  ├── RAM Analyzer: Validation, SMA Buckets, EWS & PD (app/csv_analyzer.py)
  └── BYODB Connector: CSV/XLSX, PostgreSQL, Oracle Thin, MS SQL (app/db_connector.py)

[Offline Batch / Data Warehouse Pipeline]
  python/*.py  ──►  data/synthetic/*.csv & data/features/*.csv
               ──►  PostgreSQL (sql/00..06)  ──►  Power BI (.pbix)
               ──►  deployment/models/PD_BASELINE_LR_v1.0_SYNTH.joblib
```

---

## 3. Repository Structure

```text
credit-risk-early-warning/
├── .streamlit/
│   ├── config.toml                  # Dual Light/Dark theme & server security defaults
│   └── secrets.toml.example         # Template for Google OAuth, Razorpay, Telegram, Super Admin
├── app/
│   ├── streamlit_app.py             # Main Streamlit multi-tenant SaaS UI (pages 00-07)
│   ├── csv_analyzer.py              # RAM validation, SMA bucketing, EWS tagging, PD scoring
│   ├── db_connector.py              # Read-only BYODB connector (PG, Oracle Thin, MS SQL)
│   ├── pricing.py                   # Single source of truth for plans & GST calculation
│   ├── razorpay_client.py           # Razorpay Payment Links, Orders & HMAC verification
│   ├── saas_control_plane.py        # Tenant isolation, RBAC, seats, payment approvals
│   └── telegram_otp.py              # Telegram Bot API OTP hashing, cooldown & delivery
├── python/                          # Synthetic data generator, feature build, train/eval/score
├── sql/                             # PostgreSQL schemas, dims, facts, KPI views & EWS rules
├── data/
│   ├── synthetic/                   # 6 fictional CSV datasets (SEED = 42)
│   └── features/                    # Training feature matrix (pd_training_features.csv)
├── deployment/
│   ├── models/                      # Saved PD baseline artifact & metrics JSON
│   ├── model_eval_report.json       # Latest evaluation report (synthetic)
│   ├── environment_template.md      # Secrets & env var deployment reference
│   ├── monitoring_checklist.md      # Post-deploy health & security checklist
│   └── scheduler_config.md          # Batch ETL/scoring schedule reference
├── powerbi/                         # Credit_Risk_EWIS.pbix & measure/RLS docs
├── tests/                           # 28 pytest tests (unit, UI AppTest, BYODB, live PG UAT)
├── kaashverse.manifest.json         # Federation manifest for Kaashverse portal
├── requirements.txt
└── README.md
```

---

## 4. Quick Start (Local)

```powershell
# 1. Create / activate venv & install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# 2. Configure local environment & optional Streamlit secrets (never commit these!)
Copy-Item .env.example .env
Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml

# 3. Run the Streamlit app
streamlit run app/streamlit_app.py
```

Default Free Synthetic Demo mode works **without** PostgreSQL, Google OAuth, Razorpay, or Telegram keys.

### Run Automated Tests

```powershell
# Full suite (requires local PostgreSQL running for 13 DB UAT tests)
.\.venv\Scripts\python.exe -m pytest -v

# Non-DB unit, security, billing, OTP & Streamlit AppTest checks only
.\.venv\Scripts\python.exe -m pytest tests/test_billing_and_otp.py tests/test_connector.py -v
```

---

## 5. Deployment Prep (Streamlit Community Cloud)

1. Push the repository to GitHub (verify `.env`, `.streamlit/secrets.toml`, and `data/saas_control_plane.json` are **NOT** tracked).
2. In Streamlit Community Cloud, create a new app pointing to:
   - **Main file path:** `app/streamlit_app.py`
   - **Python version:** `3.12` or `3.13` recommended on Streamlit Cloud (verify wheel compatibility for `psycopg[binary]`, `pymssql`, `oracledb`).
3. Copy the required blocks from `.streamlit/secrets.toml.example` into **App Settings -> Secrets** (see [deployment/environment_template.md](deployment/environment_template.md)).
4. Update `[auth].redirect_uri` to `https://<your-app>.streamlit.app/oauth2callback` and register that exact URI in Google Cloud Console.
5. After launch, follow [deployment/monitoring_checklist.md](deployment/monitoring_checklist.md), then fill `endpoints.demo` and update `"status"` in [kaashverse.manifest.json](kaashverse.manifest.json).

---

## 6. CR-EWIS v2.0 — Kaashverse Rs 0 Full-Stack Architecture

Alongside the existing Streamlit app (`app/streamlit_app.py`), CR-EWIS now ships the **Kaashverse.Sudarsh Rs 0 Architecture**:

- **Frontend (`web/` → Cloudflare Pages Free):** Zero-build HTML/CSS/JS using cosmic dark design tokens (`web/tokens.css`), `_headers` (HSTS, CSP, `X-Frame-Options: DENY`), real `404.html`, Portfolio KPIs + Stress Simulator, EWS Triage Workbench, Volatile RAM CSV Analyzer, Pricing, Auth/Admin/Owner Console, and Governance/Erasure Intake.
  - Cloudflare Pages settings: **Build command:** *(empty)* | **Output directory:** `web`
- **Backend API (`services/api/` → Render Free SG via `render.yaml`):** FastAPI + SQLAlchemy (`SQLite` local/CI → `Neon Serverless PostgreSQL` prod).
  - `/livez` (`GET`/`HEAD`, DB-free probe for 5-min UptimeRobot)
  - `/health` (DB latency & gateway status for 6-hour GitHub Actions monitor)
  - Prod `/docs`, `/redoc`, `/openapi.json` disabled (`404`) when `CREWIS_ENV=production`
  - Fail-closed CORS, HMAC-SHA256 sessions, DB-backed login rate-limiting, RBAC, Platform Owner approval queue, and HMAC-verified Razorpay webhook.
  - Database schema migration: `services/api/migrations/0001_crewis_saas_schema.sql`
- **CI & Monitoring (`.github/workflows/`):**
  - `ci.yml`: FastAPI tests, `pip-audit --strict`, Git-tracked secret scan (`infra/scripts/ci_secret_scan.py`), and `node --check` on `web/*.js`.
  - `health-monitor.yml`: 6-hour smoke check on `/livez`, `/health`, fail-closed `401`/`404`, and Cloudflare security headers.

### Run v2.0 Locally

```powershell
# Start FastAPI API on http://127.0.0.1:8001
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m uvicorn services.api.app.main:app --host 127.0.0.1 --port 8001 --reload

# Serve static web/ portal on http://127.0.0.1:5500
.\.venv\Scripts\python.exe -m http.server 5500 --directory web

# Run v2.0 API acceptance tests + secret scan
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m pytest services/api/tests/test_api.py -v
.\.venv\Scripts\python.exe infra/scripts/ci_secret_scan.py
```

---

## 7. Known Limitations & Planned Follow-Ups

- **Tenant Store Persistence:** `app/saas_control_plane.py` writes to a local JSON file (`data/saas_control_plane.json`). Ephemeral cloud hosts (like Streamlit Community Cloud) reset local filesystem state on redeploy/sleep. Set `SAAS_CONTROL_STORE_PATH` to a persistent volume, or migrate the control plane to Neon PostgreSQL before accepting real paid customers.
- **EWS Rule ID Alignment:** `sql/06_ews_rules.sql` and `app/csv_analyzer.py` currently map `EWS-001`..`EWS-008` to different rule definitions (behavioural/collections SQL rules vs. SMA/DPD single-match `if/elif` CSV rules). Aligning both catalogues is planned for the next release.
- **Synthetic ML Metrics:** `deployment/models/PD_BASELINE_LR_v1.0_SYNTH_metrics.json` reports `ROC-AUC = 1.0` on a small synthetic holdout (210 test rows, `positive_rate_test = 0.0143`), while `deployment/model_eval_report.json` evaluates only 13 eligible accounts (`ROC-AUC = 0.5714`). Do not treat these as real-world credit-risk benchmarks.
- **Empty SQL Transform Script:** `sql/04_transform_loan_snapshot.sql` is currently a placeholder.
- **No FastAPI Service:** Earlier docs referenced FastAPI; the current repo ships pure Streamlit. Add a dedicated FastAPI `/health` service only if needed for automated uptime checks.
