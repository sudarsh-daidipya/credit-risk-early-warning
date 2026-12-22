"""
File: python/generate_synthetic_data.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Generate realistic, 100% synthetic & tokenised Indian retail loan portfolio data
         (calibrated to realistic NBFC PAR 30/90 benchmarks) and load into PostgreSQL 19.
Compliance: Strict Data Minimisation (pseudonymous tokens only; zero real PII; adult 21+ bands).
"""

import os
import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

SEED = 42
random.seed(SEED)
np.random.seed(SEED)

OUTPUT_DIR = Path("data/synthetic")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

AS_OF_DATE = date(2026, 12, 18)  # Baseline reference date
BATCH_ID = f"BATCH_SYNTH_{AS_OF_DATE.strftime('%Y%m%d')}_01"


def get_db_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "crewis_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD") or os.getenv("POSTGRES_PASSWORD") or os.getenv("PGPASSWORD", ""),
    )


def build_master_dimensions():
    branches = pd.DataFrame([
        ("BR_MUM_01", "Mumbai CBD Belapur", "Navi Mumbai", "Maharashtra", "West"),
        ("BR_PUN_01", "Pune Hinjewadi", "Pune", "Maharashtra", "West"),
        ("BR_AMD_01", "Ahmedabad SG Highway", "Ahmedabad", "Gujarat", "West"),
        ("BR_DEL_01", "Delhi Connaught Place", "New Delhi", "Delhi", "North"),
        ("BR_LKO_01", "Lucknow Gomti Nagar", "Lucknow", "Uttar Pradesh", "North"),
        ("BR_BLR_01", "Bengaluru Koramangala", "Bengaluru", "Karnataka", "South"),
        ("BR_CHN_01", "Chennai Anna Nagar", "Chennai", "Tamil Nadu", "South"),
        ("BR_PAT_01", "Patna Boring Road", "Patna", "Bihar", "East"),
        ("BR_KOL_01", "Kolkata Salt Lake", "Kolkata", "West Bengal", "East"),
        ("BR_BPL_01", "Bhopal MP Nagar", "Bhopal", "Madhya Pradesh", "Central"),
    ], columns=["branch_code", "branch_name", "city", "state_name", "region"])

    products = pd.DataFrame([
        ("PL_STD", "Retail Personal Loan", "Personal Loan", False, 12, 48),
        ("CD_INS", "Consumer Durable EMI", "Consumer Durable", False, 6, 18),
        ("SBL_WC", "Small Business Working Capital", "Small Business Loan", False, 12, 36),
    ], columns=["product_code", "product_name", "product_family", "secured_flag", "min_tenor_m", "max_tenor_m"])

    agents = pd.DataFrame([
        ("AG_DIG_01", "Digital Reminder", "In-House Digital", "All"),
        ("AG_TEL_01", "Tele-Calling", "In-House West/North", "West"),
        ("AG_TEL_02", "Tele-Calling", "In-House South/East", "South"),
        ("AG_FLD_01", "Field Recovery", "Apex Field Partners", "West"),
        ("AG_FLD_02", "Field Recovery", "Metro Recovery Services", "North"),
        ("AG_LEG_01", "Legal Escalation", "In-House Legal Desk", "All"),
    ], columns=["agent_code", "team_name", "agency_name", "region"])

    return branches, products, agents


def generate_customers(n_customers: int = 1000) -> pd.DataFrame:
    age_bands = ["21-25", "26-35", "36-45", "46-55", "56+"]
    emp_types = ["Salaried", "Self-Employed", "Small Merchant"]
    income_bands = ["<25K", "25K-50K", "50K-1L", ">1L"]
    city_tiers = ["Tier-1", "Tier-2", "Tier-3"]
    bureau_bands = ["<650", "650-699", "700-749", "750+", "NTC"]

    rows = []
    for i in range(1, n_customers + 1):
        rows.append({
            "customer_token": f"CUST_{i:06d}",
            "age_band": random.choices(age_bands, weights=[15, 42, 26, 12, 5])[0],
            "employment_type": random.choices(emp_types, weights=[52, 30, 18])[0],
            "income_band": random.choices(income_bands, weights=[22, 43, 25, 10])[0],
            "city_tier": random.choices(city_tiers, weights=[45, 35, 20])[0],
            "bureau_score_band": random.choices(bureau_bands, weights=[12, 22, 34, 24, 8])[0],
            "is_synthetic": True,
        })
    return pd.DataFrame(rows)


def generate_loans_and_history(customers_df: pd.DataFrame, branches_df: pd.DataFrame,
                               products_df: pd.DataFrame, agents_df: pd.DataFrame):
    channels = ["Digital App", "DSA", "Branch Walk-in", "Partner NBFC"]
    modes = ["NACH", "UPI_AUTOPAY", "NEFT", "IMPS"]

    loans = []
    schedules = []
    payments = []
    activities = []
    snapshots = []

    loan_counter = 1
    txn_counter = 1
    act_counter = 1

    # Calibrated retail NBFC monthly instalment slip propensity by bureau band
    risk_map = {"<650": 0.045, "650-699": 0.025, "NTC": 0.022, "700-749": 0.010, "750+": 0.004}

    for _, cust in customers_df.iterrows():
        n_loans = random.choices([1, 2], weights=[78, 22])[0]
        base_risk = risk_map[cust["bureau_score_band"]]

        for _ in range(n_loans):
            loan_id = f"LN_{loan_counter:07d}"
            loan_counter += 1

            prod = products_df.sample(1, random_state=random.randint(1, 99999)).iloc[0]
            branch = branches_df.sample(1, random_state=random.randint(1, 99999)).iloc[0]
            channel = random.choices(channels, weights=[42, 26, 20, 12])[0]

            # Origination between Jan 2025 and Sep 2026
            days_ago = random.randint(90, 680)
            orig_date = AS_OF_DATE - timedelta(days=days_ago)

            if prod["product_code"] == "CD_INS":
                tenor = random.choice([6, 9, 12, 18])
                amount = round(random.uniform(15000, 85000), -2)
                rate = round(random.uniform(12.0, 18.0), 2)
            elif prod["product_code"] == "PL_STD":
                tenor = random.choice([12, 24, 36, 48])
                amount = round(random.uniform(50000, 500000), -3)
                rate = round(random.uniform(13.5, 22.0), 2)
            else:
                tenor = random.choice([12, 24, 36])
                amount = round(random.uniform(100000, 800000), -3)
                rate = round(random.uniform(15.0, 24.0), 2)

            r_monthly = (rate / 100.0) / 12.0
            emi = round(amount * r_monthly * ((1 + r_monthly) ** tenor) / (((1 + r_monthly) ** tenor) - 1), 2)
            maturity_date = orig_date + timedelta(days=30 * tenor)
            is_restructured = random.random() < (base_risk * 0.35)

            loans.append({
                "loan_id": loan_id,
                "customer_token": cust["customer_token"],
                "product_code": prod["product_code"],
                "branch_code": branch["branch_code"],
                "acquisition_channel": channel,
                "origination_date": orig_date,
                "maturity_date": maturity_date,
                "sanctioned_amount": amount,
                "interest_rate_pa": rate,
                "tenor_months": tenor,
                "emi_amount": emi,
                "is_restructured": is_restructured,
                "is_synthetic": True,
            })

            # Build Repayment Schedule & Payments
            rem_principal = amount
            unpaid_due_dates = []
            overdue_total = 0.0
            unpaid_sched_principal = 0.0
            missed_streak = 0

            for inst_no in range(1, tenor + 1):
                due_date = orig_date + timedelta(days=30 * inst_no)
                interest_comp = round(rem_principal * r_monthly, 2)
                principal_comp = round(min(rem_principal, emi - interest_comp), 2)
                if inst_no == tenor:
                    principal_comp = round(rem_principal, 2)
                total_due = round(principal_comp + interest_comp, 2)

                if due_date > AS_OF_DATE:
                    schedules.append({
                        "loan_id": loan_id, "instalment_no": inst_no, "schedule_version": 1,
                        "due_date": due_date, "principal_due": principal_comp, "interest_due": interest_comp,
                        "fees_due": 0.0, "total_due": total_due, "amount_paid": 0.0,
                        "schedule_status": "UPCOMING", "data_batch_id": BATCH_ID,
                    })
                    continue

                rem_principal = max(0.0, round(rem_principal - principal_comp, 2))

                # Past due instalment behaviour (roll-forward propensity if already behind)
                eff_risk = min(0.65, base_risk + (0.28 * missed_streak))
                roll = random.random()

                if roll > eff_risk:
                    # Paid on time (or within 3 days)
                    pay_date = due_date + timedelta(days=random.randint(-1, 3))
                    pay_date = min(pay_date, AS_OF_DATE)
                    payments.append({
                        "payment_txn_id": f"TXN_{txn_counter:08d}", "loan_id": loan_id,
                        "payment_date": pay_date, "due_date": due_date, "payment_amount": total_due,
                        "payment_mode": random.choice(modes), "payment_status": "SUCCESS",
                        "bounce_reason_code": None, "reversal_of_txn_id": None, "data_batch_id": BATCH_ID,
                    })
                    txn_counter += 1
                    schedules.append({
                        "loan_id": loan_id, "instalment_no": inst_no, "schedule_version": 1,
                        "due_date": due_date, "principal_due": principal_comp, "interest_due": interest_comp,
                        "fees_due": 0.0, "total_due": total_due, "amount_paid": total_due,
                        "schedule_status": "PAID", "data_batch_id": BATCH_ID,
                    })
                    missed_streak = 0
                elif roll > eff_risk * 0.65:
                    # Bounced attempt followed by partial payment
                    bounce_txn = f"TXN_{txn_counter:08d}"
                    txn_counter += 1
                    payments.append({
                        "payment_txn_id": bounce_txn, "loan_id": loan_id,
                        "payment_date": due_date, "due_date": due_date, "payment_amount": total_due,
                        "payment_mode": "NACH", "payment_status": "BOUNCED",
                        "bounce_reason_code": random.choice(["INSUFFICIENT_FUNDS", "MANDATE_EXPIRED"]),
                        "reversal_of_txn_id": None, "data_batch_id": BATCH_ID,
                    })
                    part_amt = round(total_due * 0.5, 2)
                    part_date = min(due_date + timedelta(days=random.randint(4, 12)), AS_OF_DATE)
                    payments.append({
                        "payment_txn_id": f"TXN_{txn_counter:08d}", "loan_id": loan_id,
                        "payment_date": part_date, "due_date": due_date, "payment_amount": part_amt,
                        "payment_mode": "UPI_AUTOPAY", "payment_status": "PARTIAL",
                        "bounce_reason_code": None, "reversal_of_txn_id": None, "data_batch_id": BATCH_ID,
                    })
                    txn_counter += 1
                    shortfall = round(total_due - part_amt, 2)
                    overdue_total = round(overdue_total + shortfall, 2)
                    unpaid_sched_principal = round(unpaid_sched_principal + max(0.0, principal_comp - part_amt), 2)
                    unpaid_due_dates.append(due_date)
                    schedules.append({
                        "loan_id": loan_id, "instalment_no": inst_no, "schedule_version": 1,
                        "due_date": due_date, "principal_due": principal_comp, "interest_due": interest_comp,
                        "fees_due": 0.0, "total_due": total_due, "amount_paid": part_amt,
                        "schedule_status": "PARTIAL", "data_batch_id": BATCH_ID,
                    })
                    missed_streak += 1
                else:
                    # Missed / Bounced EMI (triggers collection activity)
                    payments.append({
                        "payment_txn_id": f"TXN_{txn_counter:08d}", "loan_id": loan_id,
                        "payment_date": due_date, "due_date": due_date, "payment_amount": total_due,
                        "payment_mode": "NACH", "payment_status": "BOUNCED",
                        "bounce_reason_code": "INSUFFICIENT_FUNDS",
                        "reversal_of_txn_id": None, "data_batch_id": BATCH_ID,
                    })
                    txn_counter += 1
                    overdue_total = round(overdue_total + total_due, 2)
                    unpaid_sched_principal = round(unpaid_sched_principal + principal_comp, 2)
                    unpaid_due_dates.append(due_date)
                    schedules.append({
                        "loan_id": loan_id, "instalment_no": inst_no, "schedule_version": 1,
                        "due_date": due_date, "principal_due": principal_comp, "interest_due": interest_comp,
                        "fees_due": 0.0, "total_due": total_due, "amount_paid": 0.0,
                        "schedule_status": "OVERDUE", "data_batch_id": BATCH_ID,
                    })
                    missed_streak += 1

                    # Log collection outreach
                    act_date = min(due_date + timedelta(days=random.randint(3, 15)), AS_OF_DATE)
                    outcome = random.choice(["CONTACTED_PTP", "CONTACTED_NO_PTP", "NO_ANSWER"])
                    ptp_amt = total_due if outcome == "CONTACTED_PTP" else None
                    ptp_due = (act_date + timedelta(days=5)) if outcome == "CONTACTED_PTP" else None
                    ptp_kept = False if (outcome == "CONTACTED_PTP" and ptp_due <= AS_OF_DATE) else None

                    activities.append({
                        "activity_id": f"ACT_{act_counter:08d}", "loan_id": loan_id,
                        "agent_code": random.choice(agents_df["agent_code"].tolist()),
                        "activity_date": act_date,
                        "contact_channel": random.choice(["CALL", "WHATSAPP", "SMS", "FIELD_VISIT"]),
                        "outcome_code": outcome, "ptp_amount": ptp_amt,
                        "ptp_due_date": ptp_due, "ptp_kept_flag": ptp_kept,
                        "data_batch_id": BATCH_ID,
                    })
                    act_counter += 1

            # Compute current AS_OF_DATE snapshot & prior month snapshot for trend rules
            dpd_now = max(0, (AS_OF_DATE - min(unpaid_due_dates)).days) if unpaid_due_dates else 0
            mob = max(0, (AS_OF_DATE - orig_date).days // 30)

            # Outstanding principal = remaining future principal + unpaid past-due principal portion
            outstanding_now = round(rem_principal + unpaid_sched_principal, 2)

            if outstanding_now == 0 and overdue_total == 0:
                acct_status = "CLOSED"
            elif is_restructured:
                acct_status = "RESTRUCTURED"
            elif dpd_now > 180 and random.random() < 0.25:
                acct_status = "WRITTEN_OFF"
            else:
                acct_status = "ACTIVE"

            def bucket_label(d):
                if d == 0:
                    return "Current"
                if d <= 30:
                    return "01-30"
                if d <= 60:
                    return "31-60"
                if d <= 90:
                    return "61-90"
                return "90+"

            # Prior snapshot (30 days earlier) for roll-rate & EWS delta checks
            prior_date = AS_OF_DATE - timedelta(days=30)
            if orig_date <= prior_date:
                dpd_prev = max(0, dpd_now - 30) if dpd_now > 0 else 0
                overdue_prev = round(max(0.0, overdue_total - emi), 2) if overdue_total > 0 else 0.0
                out_prev = round(outstanding_now + (emi * 0.7 if acct_status != "CLOSED" else emi), 2)
                snapshots.append({
                    "loan_id": loan_id, "snapshot_date": prior_date,
                    "dpd": dpd_prev, "dpd_bucket": bucket_label(dpd_prev),
                    "outstanding_principal": out_prev, "overdue_amount": overdue_prev,
                    "account_status": "ACTIVE", "months_on_book": max(0, mob - 1),
                    "data_batch_id": BATCH_ID,
                })

            snapshots.append({
                "loan_id": loan_id, "snapshot_date": AS_OF_DATE,
                "dpd": dpd_now, "dpd_bucket": bucket_label(dpd_now),
                "outstanding_principal": outstanding_now, "overdue_amount": overdue_total,
                "account_status": acct_status, "months_on_book": mob,
                "data_batch_id": BATCH_ID,
            })

    return (
        pd.DataFrame(loans),
        pd.DataFrame(schedules),
        pd.DataFrame(payments),
        pd.DataFrame(activities),
        pd.DataFrame(snapshots),
    )


def load_to_postgres(branches_df, products_df, agents_df, customers_df,
                     loans_df, schedules_df, payments_df, activities_df, snapshots_df):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # Log ETL batch start
            cur.execute("""
                INSERT INTO audit.etl_batch_log (batch_id, source_system, batch_date, status, notes)
                VALUES (%s, 'SYNTHETIC_GEN', %s, 'RUNNING', 'Calibrated synthetic portfolio generation')
                ON CONFLICT (batch_id) DO UPDATE SET started_at = NOW(), status = 'RUNNING';
            """, (BATCH_ID, AS_OF_DATE))

            # Clear existing synthetic records cleanly for idempotent re-runs
            cur.execute("""
                TRUNCATE TABLE
                    audit.ews_disposition_history,
                    mart.fact_risk_score,
                    mart.fact_ews_alert,
                    mart.fact_collection_activity,
                    mart.fact_payment,
                    mart.fact_repayment_schedule,
                    mart.fact_loan_snapshot,
                    mart.dim_loan,
                    mart.dim_customer,
                    mart.dim_agent,
                    mart.dim_product,
                    mart.dim_branch
                RESTART IDENTITY CASCADE;
            """)

            # 1. Load Dimensions
            cur.executemany("""
                INSERT INTO mart.dim_branch (branch_code, branch_name, city, state_name, region)
                VALUES (%s, %s, %s, %s, %s);
            """, branches_df.values.tolist())

            cur.executemany("""
                INSERT INTO mart.dim_product (product_code, product_name, product_family, secured_flag, min_tenor_m, max_tenor_m)
                VALUES (%s, %s, %s, %s, %s, %s);
            """, products_df.values.tolist())

            cur.executemany("""
                INSERT INTO mart.dim_agent (agent_code, team_name, agency_name, region)
                VALUES (%s, %s, %s, %s);
            """, agents_df.values.tolist())

            cur.executemany("""
                INSERT INTO mart.dim_customer (customer_token, age_band, employment_type, income_band, city_tier, bureau_score_band, is_synthetic)
                VALUES (%s, %s, %s, %s, %s, %s, %s);
            """, customers_df.values.tolist())

            # Lookup surrogate keys
            cur.execute("SELECT branch_code, branch_key FROM mart.dim_branch;")
            branch_map = dict(cur.fetchall())
            cur.execute("SELECT product_code, product_key FROM mart.dim_product;")
            product_map = dict(cur.fetchall())
            cur.execute("SELECT customer_token, customer_key FROM mart.dim_customer;")
            cust_map = dict(cur.fetchall())
            cur.execute("SELECT agent_code, agent_key FROM mart.dim_agent;")
            agent_map = dict(cur.fetchall())

            # 2. Load dim_loan
            loan_rows = [
                (
                    r.loan_id, cust_map[r.customer_token], product_map[r.product_code],
                    branch_map[r.branch_code], r.acquisition_channel, r.origination_date,
                    r.maturity_date, r.sanctioned_amount, r.interest_rate_pa,
                    r.tenor_months, r.emi_amount, r.is_restructured, r.is_synthetic
                )
                for r in loans_df.itertuples()
            ]
            cur.executemany("""
                INSERT INTO mart.dim_loan (
                    loan_id, customer_key, product_key, branch_key, acquisition_channel,
                    origination_date, maturity_date, sanctioned_amount, interest_rate_pa,
                    tenor_months, emi_amount, is_restructured, is_synthetic
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);
            """, loan_rows)

            cur.execute("SELECT loan_id, loan_key, customer_key, product_key, branch_key FROM mart.dim_loan;")
            loan_lookup = {row[0]: row[1:] for row in cur.fetchall()}

            def dkey(dt):
                return int(dt.strftime("%Y%m%d"))

            # 3. Load Fact Tables
            sched_rows = [
                (
                    loan_lookup[r.loan_id][0], r.loan_id, r.instalment_no, r.schedule_version,
                    dkey(r.due_date), r.due_date, r.principal_due, r.interest_due, r.fees_due,
                    r.total_due, r.amount_paid, r.schedule_status, r.data_batch_id
                )
                for r in schedules_df.itertuples()
            ]
            cur.executemany("""
                INSERT INTO mart.fact_repayment_schedule (
                    loan_key, loan_id, instalment_no, schedule_version, due_date_key, due_date,
                    principal_due, interest_due, fees_due, total_due, amount_paid, schedule_status, data_batch_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);
            """, sched_rows)

            pay_rows = [
                (
                    r.payment_txn_id, loan_lookup[r.loan_id][0], r.loan_id,
                    dkey(r.payment_date), r.payment_date, r.due_date, r.payment_amount,
                    r.payment_mode, r.payment_status, r.bounce_reason_code, r.reversal_of_txn_id, r.data_batch_id
                )
                for r in payments_df.itertuples()
            ]
            cur.executemany("""
                INSERT INTO mart.fact_payment (
                    payment_txn_id, loan_key, loan_id, payment_date_key, payment_date, due_date,
                    payment_amount, payment_mode, payment_status, bounce_reason_code, reversal_of_txn_id, data_batch_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);
            """, pay_rows)

            if not activities_df.empty:
                act_rows = [
                    (
                        r.activity_id, loan_lookup[r.loan_id][0], r.loan_id, agent_map[r.agent_code],
                        dkey(r.activity_date), r.activity_date, r.contact_channel, r.outcome_code,
                        None if pd.isna(r.ptp_amount) else r.ptp_amount,
                        None if pd.isna(r.ptp_due_date) else r.ptp_due_date,
                        None if pd.isna(r.ptp_kept_flag) else bool(r.ptp_kept_flag),
                        r.data_batch_id
                    )
                    for r in activities_df.itertuples()
                ]
                cur.executemany("""
                    INSERT INTO mart.fact_collection_activity (
                        activity_id, loan_key, loan_id, agent_key, activity_date_key, activity_date,
                        contact_channel, outcome_code, ptp_amount, ptp_due_date, ptp_kept_flag, data_batch_id
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);
                """, act_rows)

            snap_rows = [
                (
                    loan_lookup[r.loan_id][0], r.loan_id, loan_lookup[r.loan_id][1],
                    loan_lookup[r.loan_id][2], loan_lookup[r.loan_id][3],
                    dkey(r.snapshot_date), r.snapshot_date, r.dpd, r.dpd_bucket,
                    r.outstanding_principal, r.overdue_amount, r.account_status,
                    r.months_on_book, r.data_batch_id
                )
                for r in snapshots_df.itertuples()
            ]
            cur.executemany("""
                INSERT INTO mart.fact_loan_snapshot (
                    loan_key, loan_id, customer_key, product_key, branch_key,
                    snapshot_date_key, snapshot_date, dpd, dpd_bucket,
                    outstanding_principal, overdue_amount, account_status, months_on_book, data_batch_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s);
            """, snap_rows)

            total_rows = len(loans_df) + len(schedules_df) + len(payments_df) + len(activities_df) + len(snapshots_df)
            cur.execute("""
                UPDATE audit.etl_batch_log
                SET completed_at = NOW(),
                    status = 'SUCCESS',
                    raw_row_count = %s,
                    mart_row_count = %s,
                    is_certified = TRUE
                WHERE batch_id = %s;
            """, (total_rows, total_rows, BATCH_ID))
        conn.commit()


def main():
    print("Generating calibrated synthetic Indian retail loan portfolio...")
    branches_df, products_df, agents_df = build_master_dimensions()
    customers_df = generate_customers(1000)
    loans_df, schedules_df, payments_df, activities_df, snapshots_df = generate_loans_and_history(
        customers_df, branches_df, products_df, agents_df
    )

    # Save CSV extracts to data/synthetic/
    customers_df.to_csv(OUTPUT_DIR / "customers.csv", index=False)
    loans_df.to_csv(OUTPUT_DIR / "loans.csv", index=False)
    schedules_df.to_csv(OUTPUT_DIR / "repayment_schedule.csv", index=False)
    payments_df.to_csv(OUTPUT_DIR / "payments.csv", index=False)
    activities_df.to_csv(OUTPUT_DIR / "collection_activities.csv", index=False)
    snapshots_df.to_csv(OUTPUT_DIR / "loan_snapshots.csv", index=False)

    print(f"CSVs saved to {OUTPUT_DIR}:")
    print(f"  Customers : {len(customers_df):,}")
    print(f"  Loans     : {len(loans_df):,}")
    print(f"  Schedules : {len(schedules_df):,}")
    print(f"  Payments  : {len(payments_df):,}")
    print(f"  Activities: {len(activities_df):,}")
    print(f"  Snapshots : {len(snapshots_df):,}")

    print("Loading calibrated datasets into PostgreSQL 19 (crewis_db)...")
    load_to_postgres(
        branches_df, products_df, agents_df, customers_df,
        loans_df, schedules_df, payments_df, activities_df, snapshots_df
    )
    print(f"SUCCESS: Batch {BATCH_ID} loaded and certified in crewis_db.")


if __name__ == "__main__":
    main()