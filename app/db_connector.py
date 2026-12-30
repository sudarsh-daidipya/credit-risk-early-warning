"""
File: app/db_connector.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Multi-Tenant SaaS Data Source Connector supporting:
         - FREE_DEMO: Built-in volatile synthetic portfolio only (external sources locked)
         - PAID_TENANT BYODB: CSV/Excel (RAM), PostgreSQL (psycopg), Oracle Thin Mode (oracledb),
           and Microsoft SQL Server (pymssql / sqlalchemy) with zero disk persistence of credentials.
Compliance: Enforces read-only SELECT validation, zero credential auto-fill, and volatile RAM storage.
"""

import re
from typing import Tuple

import pandas as pd
import streamlit as st

from app.csv_analyzer import prepare_uploaded_portfolio
from app.pricing import PLANS, format_inr_exact

DB_ENGINES = [
    "CSV / Excel Upload (Volatile RAM)",
    "PostgreSQL (psycopg)",
    "Oracle Database (Thin Mode)",
    "Microsoft SQL Server (pymssql)",
]

DEFAULT_PORTS = {
    "PostgreSQL (psycopg)": "5432",
    "Oracle Database (Thin Mode)": "1521",
    "Microsoft SQL Server (pymssql)": "1433",
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.$]*$")
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|EXEC|EXECUTE|MERGE|GRANT|REVOKE|CREATE|COPY|CALL|INTO)\b",
    re.IGNORECASE,
)
_SQL_COMMENT_OR_STR_RE = re.compile(r"(--[^\n]*|/\*[\s\S]*?\*/|'([^']|'')*')")


def get_active_source() -> str:
    """Returns active tenant data source mode: SYNTHETIC_DEMO, CSV_UPLOAD, or BYODB_SQL."""
    return str(st.session_state.get("tenant_data_mode", "SYNTHETIC_DEMO"))


def _validate_readonly_query(query_mode: str, table_name: str, custom_sql: str) -> str:
    """Validates and returns a safe read-only SELECT statement."""
    if query_mode == "Table / View Name":
        tbl = table_name.strip()
        if not tbl or not _IDENTIFIER_RE.match(tbl):
            raise ValueError("Enter a valid schema.table or view name (letters, numbers, underscores, and dots only).")
        return f"SELECT * FROM {tbl}"

    sql = custom_sql.strip().rstrip(";").strip()
    if not sql:
        raise ValueError("Enter a read-only SELECT query.")
    # Strip SQL comments and single-quoted string literals before keyword checks
    sanitized = _SQL_COMMENT_OR_STR_RE.sub(" ", sql).strip()
    if not re.match(r"^(SELECT|WITH)\b", sanitized, flags=re.IGNORECASE):
        raise ValueError("Security Policy: Only read-only SELECT queries are permitted in BYODB mode.")
    if _FORBIDDEN_SQL_RE.search(sanitized):
        raise ValueError("Security Policy: Write or DDL statements are blocked in BYODB mode.")
    if ";" in sanitized:
        raise ValueError("Security Policy: Multiple SQL statements are not permitted.")
    return sql


def test_and_fetch_byodb(
    engine: str,
    host: str,
    port: str,
    database: str,
    username: str,
    password: str,
    query_mode: str,
    table_name: str,
    custom_sql: str,
) -> Tuple[pd.DataFrame, str]:
    """Connects to client PostgreSQL, Oracle (Thin Mode), or MS SQL Server in RAM and returns raw DataFrame."""
    h = host.strip()
    p_str = port.strip() or DEFAULT_PORTS.get(engine, "")
    db = database.strip()
    user = username.strip()

    if not h or not db or not user or not password:
        raise ValueError("Host, Database/Service Name, Username, and Password are all required.")

    try:
        port_int = int(p_str)
    except ValueError as exc:
        raise ValueError(f"Invalid port '{p_str}'. Enter a numeric port between 1 and 65535.") from exc
    if not (1 <= port_int <= 65535):
        raise ValueError(f"Invalid port '{port_int}'. Enter a port between 1 and 65535.")
    sql = _validate_readonly_query(query_mode, table_name, custom_sql)

    if engine == "PostgreSQL (psycopg)":
        import psycopg

        with psycopg.connect(
            host=h,
            port=port_int,
            dbname=db,
            user=user,
            password=password,
            connect_timeout=8,
            autocommit=False,
        ) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [desc[0] for desc in cur.description] if cur.description else []
                rows = cur.fetchall()
            conn.rollback()
        raw_df = pd.DataFrame(rows, columns=cols)
        label = f"PostgreSQL @ {h}:{port_int}/{db}"
        return raw_df, label

    if engine == "Oracle Database (Thin Mode)":
        import oracledb

        # Pure-Python Thin Mode requires zero Oracle Instant Client binaries on cloud servers
        dsn = oracledb.makedsn(h, port_int, service_name=db)
        with oracledb.connect(user=user, password=password, dsn=dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [desc[0] for desc in cur.description] if cur.description else []
                rows = cur.fetchall()
        raw_df = pd.DataFrame(rows, columns=cols)
        label = f"Oracle Thin @ {h}:{port_int}/{db}"
        return raw_df, label

    if engine == "Microsoft SQL Server (pymssql)":
        import pymssql

        with pymssql.connect(
            server=h,
            port=port_int,
            user=user,
            password=password,
            database=db,
            login_timeout=8,
            timeout=20,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [desc[0] for desc in cur.description] if cur.description else []
                rows = cur.fetchall()
        raw_df = pd.DataFrame(rows, columns=cols)
        label = f"MS SQL Server @ {h}:{port_int}/{db}"
        return raw_df, label

    raise ValueError(f"Unsupported database engine: {engine}")


def render_data_source_sidebar(is_paid_tenant: bool, on_upgrade_click) -> None:
    """Renders tenant-isolated Data Source & BYODB panel in the sidebar with zero auto-fill."""
    with st.expander("🔌 Data Source & BYODB Connector", expanded=True):
        if not is_paid_tenant:
            st.session_state["tenant_data_mode"] = "SYNTHETIC_DEMO"
            st.info(
                "**Tier 1 - Free Synthetic Demo Mode:** Running on built-in synthetic 21+ NBFC portfolio data in volatile RAM."
            )
            st.caption(
                "🔒 Custom CSV/Excel uploads, PostgreSQL, Oracle Thin, and MS SQL Server BYODB connectors are locked in Free Demo Mode."
            )
            if st.button(
                f"⚡ Upgrade Workspace (from {format_inr_exact(PLANS['TEST'].base_price_inr)})",
                key="sidebar_upgrade_btn",
                width="stretch",
            ):
                on_upgrade_click()
            return

        # Tier 2: Paid Dedicated Tenant Workspace
        source_choice = st.radio(
            "Select Portfolio Source",
            [
                "Synthetic Demo Portfolio",
                "CSV / Excel Upload (Volatile RAM)",
                "External Database (BYODB)",
            ],
            key="paid_source_radio",
        )

        if source_choice == "Synthetic Demo Portfolio":
            st.session_state["tenant_data_mode"] = "SYNTHETIC_DEMO"
            st.caption("Active: Certified synthetic NBFC portfolio in volatile session RAM.")

        elif source_choice == "CSV / Excel Upload (Volatile RAM)":
            up_file = st.file_uploader(
                "Upload Loan Snapshot (.csv / .xlsx)",
                type=["csv", "xlsx"],
                key="tenant_portfolio_uploader",
                help="Required columns: loan_id, dpd, outstanding_principal. Processed strictly in RAM.",
            )
            if up_file is not None:
                try:
                    raw = (
                        pd.read_csv(up_file)
                        if up_file.name.lower().endswith(".csv")
                        else pd.read_excel(up_file)
                    )
                    scored = prepare_uploaded_portfolio(raw)
                    st.session_state["tenant_uploaded_df"] = scored
                    st.session_state["tenant_uploaded_name"] = up_file.name
                    st.session_state["tenant_data_mode"] = "CSV_UPLOAD"
                    st.success(f"Loaded {len(scored):,} loans in volatile RAM.")
                except Exception as exc:
                    st.error(f"File validation failed: {exc}")

            if st.session_state.get("tenant_data_mode") == "CSV_UPLOAD":
                if st.button("Clear Uploaded File from RAM", key="clear_ram_csv_btn", width="stretch"):
                    st.session_state.pop("tenant_uploaded_df", None)
                    st.session_state.pop("tenant_uploaded_name", None)
                    st.session_state["tenant_data_mode"] = "SYNTHETIC_DEMO"
                    st.rerun()

        else:
            # BYODB: PostgreSQL, Oracle Thin Mode, Microsoft SQL Server (Zero Auto-Fill)
            db_engine = st.selectbox(
                "Database Engine",
                [
                    "PostgreSQL (psycopg)",
                    "Oracle Database (Thin Mode)",
                    "Microsoft SQL Server (pymssql)",
                ],
                key="byodb_engine_sel",
            )
            host_in = st.text_input("Host / Endpoint", value="", placeholder="e.g., db.client-nbfc.internal", key="byodb_host")
            port_in = st.text_input("Port", value="", placeholder=DEFAULT_PORTS[db_engine], key="byodb_port")
            db_in = st.text_input("Database / Oracle Service Name", value="", placeholder="e.g., ORCLPDB1 or risk_mart", key="byodb_db")
            user_in = st.text_input("Read-Only Username", value="", placeholder="e.g., crewis_ro_user", key="byodb_user")
            pwd_in = st.text_input("Password", value="", type="password", placeholder="••••••••", key="byodb_pwd")

            q_mode = st.radio(
                "Query Mode",
                ["Table / View Name", "Custom Read-Only SELECT"],
                horizontal=True,
                key="byodb_qmode",
            )
            if q_mode == "Table / View Name":
                tbl_in = st.text_input("Schema.Table / View", value="", placeholder="e.g., mart.vw_loan_snapshot", key="byodb_tbl")
                sql_in = ""
            else:
                tbl_in = ""
                sql_in = st.text_area(
                    "Read-Only SELECT Query",
                    value="",
                    placeholder="SELECT loan_id, product_code, region, dpd, outstanding_principal, overdue_amount FROM mart.loan_snapshot",
                    key="byodb_sql",
                )

            if st.button("🔌 Test & Connect", type="primary", key="byodb_connect_btn", width="stretch"):
                try:
                    raw_sql_df, conn_label = test_and_fetch_byodb(
                        engine=db_engine,
                        host=host_in,
                        port=port_in,
                        database=db_in,
                        username=user_in,
                        password=pwd_in,
                        query_mode=q_mode,
                        table_name=tbl_in,
                        custom_sql=sql_in,
                    )
                    scored_sql_df = prepare_uploaded_portfolio(raw_sql_df)
                    st.session_state["tenant_byodb_df"] = scored_sql_df
                    st.session_state["tenant_byodb_label"] = conn_label
                    st.session_state["tenant_data_mode"] = "BYODB_SQL"
                    st.success(f"Connected ({conn_label}) - {len(scored_sql_df):,} rows loaded into volatile RAM.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Connection / Schema Error: {exc}")

            if st.session_state.get("tenant_data_mode") == "BYODB_SQL":
                st.caption(f"Connected: `{st.session_state.get('tenant_byodb_label', 'Client DB')}`")
                if st.button("Disconnect & Purge RAM Session", key="byodb_disconnect_btn", width="stretch"):
                    st.session_state.pop("tenant_byodb_df", None)
                    st.session_state.pop("tenant_byodb_label", None)
                    st.session_state["tenant_data_mode"] = "SYNTHETIC_DEMO"
                    st.rerun()