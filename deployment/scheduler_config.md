# CR-EWIS Batch Scheduler Configuration

CR-EWIS includes offline Python batch scripts for synthetic data generation, feature building, baseline PD model training, evaluation, and account scoring.

## Recommended Batch Order

1. `python/generate_synthetic_data.py` — Generates synthetic CSVs in `data/synthetic/` (`SEED = 42`) and optionally loads PostgreSQL.
2. `python/validate_data.py` — Validates data quality constraints prior to warehouse/feature load.
3. `python/build_features.py` — Builds `data/features/pd_training_features.csv`.
4. `python/train_baseline_model.py` — Trains LR baseline & HistGradientBoosting challenger and writes `deployment/models/PD_BASELINE_LR_v1.0_SYNTH.joblib`.
5. `python/evaluate_model.py` — Updates `deployment/model_eval_report.json`.
6. `python/score_accounts.py` — Scores eligible (`<30 DPD`) accounts into the PostgreSQL `mart.fact_risk_score` table.

## Example Schedules

### Linux / Cron (UTC)
```cron
# Daily 01:00 UTC: validate & score eligible accounts
0 1 * * * cd /opt/crewis && .venv/bin/python python/validate_data.py && .venv/bin/python python/score_accounts.py >> /var/log/crewis_batch.log 2>&1

# Weekly Sunday 02:00 UTC: rebuild features & evaluate baseline model
0 2 * * 0 cd /opt/crewis && .venv/bin/python python/build_features.py && .venv/bin/python python/evaluate_model.py >> /var/log/crewis_eval.log 2>&1
```

### Windows Task Scheduler (Local)
- **Program:** `K:\Banking Domain\credit-risk-early-warning\.venv\Scripts\python.exe`
- **Arguments:** `python\score_accounts.py`
- **Start in:** `K:\Banking Domain\credit-risk-early-warning`
- Ensure the local PostgreSQL service is running before triggering DB-backed jobs.

> Note: Streamlit Community Cloud does not run OS cron jobs. Run batch scoring/evaluation externally (local, GitHub Actions, or a worker VM).
