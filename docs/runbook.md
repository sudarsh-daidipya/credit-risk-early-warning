# Operations & Disaster Recovery Runbook — CR-EWIS (`v1.0`)

- **Application:** Credit Risk, Loan Portfolio & Early Warning Intelligence System (CR-EWIS)
- **Database:** PostgreSQL 19 (`crewis_db` on `localhost:5432`, user `postgres`)
- **Web Portal:** Streamlit (`app/streamlit_app.py` on `http://localhost:8501`)
- **BI Semantic Layer:** Power BI Desktop (`powerbi/Credit_Risk_EWIS.pbix`, Import mode)

---

## 1. End-to-End Daily / Batch Execution Sequence
Execute from repository root (`K:\Banking Domain\credit-risk-early-warning`) with `.venv` active:

1. **Generate / Ingest Batch Data:**
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python python/generate_synthetic_data.py