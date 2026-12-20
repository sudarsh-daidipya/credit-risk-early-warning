import os
import sys
from pathlib import Path
import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.csv_analyzer import prepare_uploaded_portfolio  # noqa: E402

load_dotenv()

REQUIRED_MART_OBJECTS = {
    "vw_latest_loan_snapshot",
    "fact_ews_alert",
    "fact_risk_score",
    "fact_payment",
}


def get_default_dsn() -> str:
    return (
        f"host={os.getenv('DB_HOST') or os.getenv('PGHOST', 'localhost')} "
        f"port={os.getenv('DB_PORT') or os.getenv('PGPORT', '5432')} "
        f"dbname={os.getenv('DB_NAME') or os.getenv('PGDATABASE', 'crewis_db')} "
        f"user={os.getenv('DB_USER') or os.getenv('PGUSER', 'postgres')} "
        f"password={os.getenv('DB_PASSWORD') or os.getenv('POSTGRES_PASSWORD') or os.getenv('PGPASSWORD', '')}"
    )


def get_active_source() -> str:
    """Returns one of: 'SYNTHETIC', 'CLIENT_DB', 'CSV_UPLOAD'."""
    return st.session_state.get("active_data_source", "SYNTHETIC")


def get_active_dsn() -> str:
    if get_active_source() == "CLIENT_DB" and st.session_state.get("custom_db_dsn"):
        return st.session_state["custom_db_dsn"]
    return get_default_dsn()


def verify_and_connect_postgres(
    host: str,
    port: str,
    dbname: str,
    user: str,
    password: str,
    sslmode: str = "prefer",
) -> tuple[bool, str]:
    clean_host = host.strip()
    clean_port = port.strip() or "5432"
    clean_db = dbname.strip()
    clean_user = user.strip()

    dsn = (
        f"host={clean_host} port={clean_port} dbname={clean_db} "
        f"user={clean_user} password={password} sslmode={sslmode} "
        f"connect_timeout=5 options='-c default_transaction_read_only=on'"
    )

    try:
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'mart';
                    """
                )
                existing = {row[0] for row in cur.fetchall()}

        missing = REQUIRED_MART_OBJECTS - existing
        if missing:
            return (
                False,
                f"Connected to `{clean_db}`, but missing required `mart` tables/views: {', '.join(sorted(missing))}",
            )

        st.session_state["custom_db_dsn"] = dsn
        st.session_state["custom_db_label"] = f"{clean_db}@{clean_host}:{clean_port}"
        st.session_state["active_data_source"] = "CLIENT_DB"
        st.session_state.pop("uploaded_portfolio_df", None)
        return True, f"Connected securely (Read-Only) to `{clean_db}@{clean_host}`!"
    except Exception as exc:
        return False, f"Connection failed: {exc}"


def fetch_sql_df(query: str, params: tuple | None = None) -> pd.DataFrame:
    """Executes read-only SQL against the currently active PostgreSQL source."""
    dsn = get_active_dsn()
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description] if cur.description else []
    return pd.DataFrame(rows, columns=cols)


def clear_session_connections() -> None:
    for key in (
        "custom_db_dsn",
        "custom_db_label",
        "uploaded_portfolio_df",
        "uploaded_file_name",
    ):
        st.session_state.pop(key, None)
    st.session_state["active_data_source"] = "SYNTHETIC"


def render_data_source_sidebar() -> None:
    with st.sidebar.expander("🔌 Data Source Connector", expanded=True):
        options = [
            "Synthetic Demo (Default)",
            "Connect Client PostgreSQL",
            "Upload CSV / Excel File",
        ]
        current = get_active_source()
        default_idx = {"SYNTHETIC": 0, "CLIENT_DB": 1, "CSV_UPLOAD": 2}.get(current, 0)

        selected = st.radio(
            "Select Data Source",
            options,
            index=default_idx,
            key="connector_mode_radio",
        )

        if selected == "Synthetic Demo (Default)":
            if current != "SYNTHETIC":
                clear_session_connections()
                st.rerun()
            st.caption("Active: Certified local synthetic warehouse (`crewis_db`).")
            return

        if selected == "Connect Client PostgreSQL":
            st.caption("Credentials stay in browser RAM only (zero disk storage, read-only enforced).")
            with st.form("client_pg_form"):
                host = st.text_input("Host", placeholder="db.client-nbfc.internal")
                port = st.text_input("Port", value="5432")
                dbname = st.text_input("Database Name", placeholder="crewis_mart")
                user = st.text_input("Read-Only User", placeholder="crewis_ro")
                password = st.text_input("Password", type="password")
                sslmode = st.selectbox("SSL Mode", ["prefer", "require", "disable"], index=0)
                connect_btn = st.form_submit_button("Test & Connect")

            if connect_btn:
                if not all([host, port, dbname, user, password]):
                    st.error("Please fill all database connection fields.")
                else:
                    ok, msg = verify_and_connect_postgres(host, port, dbname, user, password, sslmode)
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)

            if current == "CLIENT_DB":
                st.info(f"Connected: `{st.session_state.get('custom_db_label')}`")
                if st.button("Disconnect Client DB"):
                    clear_session_connections()
                    st.rerun()
            return

        if selected == "Upload CSV / Excel File":
            st.caption("Upload loan snapshot CSV/XLSX (required: `loan_id`, `dpd`, `outstanding_principal`).")
            up_file = st.file_uploader("Choose CSV or Excel", type=["csv", "xlsx"], key="client_file_uploader")
            if up_file is not None:
                try:
                    raw_df = pd.read_csv(up_file) if up_file.name.lower().endswith(".csv") else pd.read_excel(up_file)
                    scored_df = prepare_uploaded_portfolio(raw_df)
                    st.session_state["uploaded_portfolio_df"] = scored_df
                    st.session_state["uploaded_file_name"] = up_file.name
                    st.session_state["active_data_source"] = "CSV_UPLOAD"
                    st.session_state.pop("custom_db_dsn", None)
                    st.success(f"Loaded & scored {len(scored_df):,} loans from `{up_file.name}`!")
                except Exception as exc:
                    st.error(f"File validation error: {exc}")

            if current == "CSV_UPLOAD" and "uploaded_portfolio_df" in st.session_state:
                st.info(f"Active File: `{st.session_state.get('uploaded_file_name')}`")
                if st.button("Clear Uploaded File"):
                    clear_session_connections()
                    st.rerun()