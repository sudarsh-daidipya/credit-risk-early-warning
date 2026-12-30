"""Pure-Python read-only BYODB connector hub (zero Streamlit dependency, zero disk persistence)."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import sqlite3
import tempfile
from typing import Any

import pandas as pd

MAX_BYODB_ROWS = 50_000
MAX_FILE_BYTES = 5 * 1024 * 1024

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.$]*$")
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|EXEC|EXECUTE|MERGE|GRANT|REVOKE|CREATE|COPY|CALL|INTO|ATTACH|DETACH|PRAGMA)\b",
    re.IGNORECASE,
)
_SQL_COMMENT_OR_STR_RE = re.compile(r"(--[^\n]*|/\*[\s\S]*?\*/|'([^']|'')*')")

ENGINE_CATALOG: list[dict[str, Any]] = [
    {"id": "csv_excel", "label": "CSV / Excel (.csv, .xlsx)", "mode": "file", "default_port": "", "min_plan": "TEST"},
    {"id": "sqlite", "label": "SQLite (.db / .sqlite file)", "mode": "sqlite", "default_port": "", "min_plan": "TEST"},
    {"id": "postgresql", "label": "PostgreSQL", "mode": "sql", "default_port": "5432", "min_plan": "LITE"},
    {"id": "oracle", "label": "Oracle Database (Thin Mode)", "mode": "sql", "default_port": "1521", "min_plan": "PRO"},
    {"id": "mssql", "label": "Microsoft SQL Server", "mode": "sql", "default_port": "1433", "min_plan": "PRO"},
    {"id": "mongodb", "label": "MongoDB", "mode": "mongo", "default_port": "27017", "min_plan": "PRO"},
]

PLAN_RANK = {"FREE_DEMO": 0, "TEST": 1, "LITE": 2, "PRO": 3}


def check_plan_access(plan_code: str, engine_id: str, is_owner: bool = False) -> bool:
    if is_owner:
        return True
    eng = next((e for e in ENGINE_CATALOG if e["id"] == engine_id), None)
    if not eng:
        return False
    return PLAN_RANK.get(plan_code.upper(), 0) >= PLAN_RANK.get(eng["min_plan"], 99)


def validate_readonly_query(query_mode: str, table_name: str, custom_sql: str) -> str:
    """Allow strictly read-only SELECT/WITH queries or validated table identifiers."""
    if query_mode == "table":
        tbl = (table_name or "").strip()
        if not tbl or not _IDENTIFIER_RE.match(tbl):
            raise ValueError("Enter a valid schema.table or view name (letters, numbers, underscores, dots only).")
        return f"SELECT * FROM {tbl}"

    sql = (custom_sql or "").strip().rstrip(";").strip()
    if not sql:
        raise ValueError("Enter a read-only SELECT query.")
    sanitized = _SQL_COMMENT_OR_STR_RE.sub(" ", sql).strip()
    if not re.match(r"^(SELECT|WITH)\b", sanitized, flags=re.IGNORECASE):
        raise ValueError("Security Policy: Only read-only SELECT or WITH queries are permitted.")
    if _FORBIDDEN_SQL_RE.search(sanitized):
        raise ValueError("Security Policy: Write, DDL, or administrative SQL statements are blocked.")
    if ";" in sanitized:
        raise ValueError("Security Policy: Multiple SQL statements are not permitted.")
    return sql


def validate_external_host(host: str, is_production: bool) -> str:
    """Block loopback/link-local/cloud metadata SSRF targets in production."""
    h = (host or "").strip()
    if not h:
        raise ValueError("Database host / endpoint is required.")
    if not is_production:
        return h

    lower_h = h.lower()
    if lower_h in ("localhost", "localhost.localdomain") or lower_h.endswith(".internal"):
        raise ValueError("Security Policy: Local or internal hostnames are blocked in production.")
    try:
        infos = socket.getaddrinfo(h, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{h}'. Verify the hostname and public firewall access.") from exc
    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_private:
            raise ValueError("Security Policy: Private, loopback, or metadata IP addresses are blocked in production.")
    return h


def _parse_port(raw_port: str | int | None, default_port: int) -> int:
    if raw_port is None or str(raw_port).strip() == "":
        return default_port
    try:
        port_int = int(str(raw_port).strip())
    except ValueError as exc:
        raise ValueError(f"Invalid port '{raw_port}'.") from exc
    if not (1 <= port_int <= 65535):
        raise ValueError(f"Port must be between 1 and 65535 (got {port_int}).")
    return port_int


def fetch_sqlite_upload(db_bytes: bytes, query_mode: str, table_name: str, custom_sql: str) -> tuple[pd.DataFrame, str]:
    """Read SQLite file bytes in read-only mode via an auto-deleted temp file."""
    if not db_bytes or len(db_bytes) > MAX_FILE_BYTES:
        raise ValueError("SQLite file must be non-empty and under 5 MB.")
    if not db_bytes.startswith(b"SQLite format 3\x00"):
        raise ValueError("Invalid SQLite file header (expected SQLite format 3 database).")
    sql = validate_readonly_query(query_mode, table_name, custom_sql)

    fd, tmp_path = tempfile.mkstemp(suffix=".sqlite")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(db_bytes)
        uri = f"file:{tmp_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            conn.execute("PRAGMA query_only = ON;")
            cur = conn.execute(sql)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchmany(MAX_BYODB_ROWS)
        finally:
            conn.close()
        return pd.DataFrame(rows, columns=cols), "SQLite Upload (Read-Only RAM)"
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def fetch_external_database(
    engine: str,
    host: str,
    port: str | int | None,
    database: str,
    username: str,
    password: str,
    query_mode: str,
    table_name: str,
    custom_sql: str,
    mongo_filter_json: str = "",
    mongo_uri: str = "",
    is_production: bool = True,
) -> tuple[pd.DataFrame, str]:
    """Fetch read-only rows (capped at MAX_BYODB_ROWS) from PG, Oracle Thin, MSSQL, or MongoDB."""
    eng = (engine or "").strip().lower()
    db_name = (database or "").strip()

    if eng == "mongodb":
        if not db_name:
            raise ValueError("MongoDB database name is required.")
        collection_name = (table_name or "").strip()
        if not collection_name or not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]*$", collection_name):
            raise ValueError("Enter a valid MongoDB collection name.")
        query_filter: dict[str, Any] = {}
        if (mongo_filter_json or "").strip():
            try:
                parsed = json.loads(mongo_filter_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid MongoDB JSON filter: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("MongoDB filter must be a JSON object.")
            query_filter = parsed

        from pymongo import MongoClient

        if mongo_uri.strip():
            uri = mongo_uri.strip()
            if not (uri.startswith("mongodb://") or uri.startswith("mongodb+srv://")):
                raise ValueError("MongoDB URI must start with mongodb:// or mongodb+srv://.")
            if is_production and re.search(r"@?(localhost|127\.0\.0\.1|169\.254\.)", uri, re.IGNORECASE):
                raise ValueError("Security Policy: Local or metadata MongoDB URIs are blocked in production.")
            client = MongoClient(uri, serverSelectionTimeoutMS=8000, socketTimeoutMS=15000)
            label = f"MongoDB URI/{db_name}.{collection_name}"
        else:
            safe_host = validate_external_host(host, is_production=is_production)
            port_int = _parse_port(port, 27017)
            if not username.strip() or not password:
                raise ValueError("MongoDB Username and Password (or full URI) are required.")
            client = MongoClient(
                host=safe_host,
                port=port_int,
                username=username.strip(),
                password=password,
                authSource=db_name,
                serverSelectionTimeoutMS=8000,
                socketTimeoutMS=15000,
            )
            label = f"MongoDB @ {safe_host}:{port_int}/{db_name}.{collection_name}"
        try:
            docs = list(client[db_name][collection_name].find(query_filter, {"_id": 0}).limit(MAX_BYODB_ROWS))
        finally:
            client.close()
        return pd.DataFrame(docs), label

    # SQL engines
    safe_host = validate_external_host(host, is_production=is_production)
    if not db_name or not (username or "").strip() or not password:
        raise ValueError("Host, Database/Service Name, Username, and Password are required.")
    sql = validate_readonly_query(query_mode, table_name, custom_sql)

    if eng == "postgresql":
        import psycopg

        port_int = _parse_port(port, 5432)
        with psycopg.connect(
            host=safe_host,
            port=port_int,
            dbname=db_name,
            user=username.strip(),
            password=password,
            connect_timeout=8,
            autocommit=False,
        ) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchmany(MAX_BYODB_ROWS)
            conn.rollback()
        return pd.DataFrame(rows, columns=cols), f"PostgreSQL @ {safe_host}:{port_int}/{db_name}"

    if eng == "oracle":
        import oracledb

        port_int = _parse_port(port, 1521)
        dsn = oracledb.makedsn(safe_host, port_int, service_name=db_name)
        with oracledb.connect(user=username.strip(), password=password, dsn=dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchmany(MAX_BYODB_ROWS)
        return pd.DataFrame(rows, columns=cols), f"Oracle Thin @ {safe_host}:{port_int}/{db_name}"

    if eng == "mssql":
        import pymssql

        port_int = _parse_port(port, 1433)
        with pymssql.connect(
            server=safe_host,
            port=port_int,
            user=username.strip(),
            password=password,
            database=db_name,
            login_timeout=8,
            timeout=20,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchmany(MAX_BYODB_ROWS)
        return pd.DataFrame(rows, columns=cols), f"MS SQL Server @ {safe_host}:{port_int}/{db_name}"

    raise ValueError(f"Unsupported database engine '{engine}'.")
