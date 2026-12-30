# CR-EWIS Data Directory

All datasets in this directory are **100% synthetic and non-identifiable** (`SEED = 42`).

- `synthetic/` — Generated fictional CSVs (`customers.csv`, `loans.csv`, `repayment_schedule.csv`, `payments.csv`, `collection_activities.csv`, `loan_snapshots.csv`).
- `features/` — Engineered training feature matrix (`pd_training_features.csv`) used by `python/train_baseline_model.py`.
- `saas_control_plane.json` — Runtime tenant/auth/payment store (gitignored — never commit!).

Do **not** place real customer PII, Aadhaar/PAN, bank account numbers, or unmasked exports in this folder.
