"""Positive & negative acceptance tests for CR-EWIS v2.0 FastAPI API."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import pathlib
import tempfile

import pytest
from fastapi.testclient import TestClient

from services.api.app.config import Settings, parse_cors_origins
from services.api.app.database import normalize_database_url
from services.api.app.main import create_app


@pytest.fixture()
def api_client():
    with tempfile.TemporaryDirectory() as td:
        db_path = pathlib.Path(td) / "test_api.db"
        cfg = Settings(
            env="local",
            database_url=f"sqlite:///{db_path.as_posix()}",
            session_secret="test-secret-for-unit-tests-only-1234567890",
            platform_owner_email="owner@crewis.test",
            platform_owner_phone="9876543210",
            platform_owner_password="OwnerStrongPassword!",
            platform_owner_name="Test Owner",
            razorpay_webhook_secret="rzp_wh_test_secret_xyz",
            cors_origins_raw="https://crewis-analytics.pages.dev,http://127.0.0.1:8001",
        )
        app = create_app(settings_override=cfg)
        with TestClient(app) as client:
            yield client
        app.state.engine.dispose()


def test_cors_and_db_url_fail_closed():
    assert parse_cors_origins("*,https://example.com,http://*.evil.test") == ["https://example.com"]
    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    with pytest.raises(ValueError):
        normalize_database_url("mysql://bad")


def test_production_hides_docs():
    with tempfile.TemporaryDirectory() as td:
        db_path = pathlib.Path(td) / "prod.db"
        cfg = Settings(
            env="production",
            database_url=f"sqlite:///{db_path.as_posix()}",
            session_secret="prod-test-secret-1234567890",
        )
        prod_app = create_app(settings_override=cfg)
        with TestClient(prod_app) as c:
            assert c.get("/docs").status_code == 404
            assert c.get("/redoc").status_code == 404
            assert c.get("/openapi.json").status_code == 404
            assert c.get("/livez").status_code == 200
            assert c.head("/livez").status_code == 200
        prod_app.state.engine.dispose()


def test_health_overview_portfolio_and_ews(api_client: TestClient):
    h = api_client.get("/health")
    assert h.status_code == 200 and h.json()["status"] == "healthy"

    ov = api_client.get("/api/v1/public/overview")
    assert ov.status_code == 200
    plan_totals = {p["code"]: p["total_inr"] for p in ov.json()["plans"]}
    assert plan_totals == {"TEST": 50.0, "LITE": 500.0, "PRO": 1499.0}

    port = api_client.get("/api/v1/public/portfolio/summary?stress_pct=20")
    assert port.status_code == 200
    assert port.json()["kpis"]["total_loans"] > 0
    assert port.json()["synthetic_only"] is True

    ews = api_client.get("/api/v1/public/ews/alerts")
    assert ews.status_code == 200
    assert "alerts" in ews.json()


def test_fail_closed_auth_and_csv_validation(api_client: TestClient):
    assert api_client.get("/api/v1/admin/workspace").status_code == 401
    assert api_client.get("/api/v1/owner/overview").status_code == 401
    assert api_client.get("/api/v1/workspace/ews/alerts").status_code == 401

    good_csv = (
        "loan_id,dpd,outstanding_principal,overdue_amount,bounce_count_60d\n"
        "LN_1,0,100000,0,0\n"
        "LN_2,15,80000,4000,2\n"
        "LN_3,95,50000,12000,3\n"
    ).encode("utf-8")
    r = api_client.post(
        "/api/v1/public/portfolio/analyze-csv",
        files={"file": ("sample.csv", io.BytesIO(good_csv), "text/csv")},
    )
    assert r.status_code == 200
    assert r.json()["summary"]["kpis"]["total_loans"] == 3
    assert r.json()["summary"]["kpis"]["eligible_pd_accounts"] == 2  # UAT-009 excludes 95 DPD

    bad_csv = b"loan_id,dpd,outstanding_principal\nLN_BAD,-5,10000\n"
    r_bad = api_client.post(
        "/api/v1/public/portfolio/analyze-csv",
        files={"file": ("bad.csv", io.BytesIO(bad_csv), "text/csv")},
    )
    assert r_bad.status_code == 400 and "UAT-001" in r_bad.json()["detail"]

    r_ext = api_client.post(
        "/api/v1/public/portfolio/analyze-csv",
        files={"file": ("bad.txt", io.BytesIO(b"hi"), "text/plain")},
    )
    assert r_ext.status_code == 400


def test_full_saas_lifecycle_rbac_owner_approval_and_webhook(api_client: TestClient):
    # Reserved owner email blocked on public signup
    r_spoof = api_client.post(
        "/api/v1/auth/signup",
        json={
            "org_name": "Spoof Co",
            "admin_name": "Spoof",
            "admin_email": "owner@crewis.test",
            "admin_password": "password123",
            "plan_code": "LITE",
        },
    )
    assert r_spoof.status_code == 403

    # Tenant signup
    r_su = api_client.post(
        "/api/v1/auth/signup",
        json={
            "org_name": "Delta NBFC",
            "admin_name": "Delta Admin",
            "admin_email": "admin@delta.test",
            "admin_password": "StrongPassword123",
            "phone": "9123456789",
            "plan_code": "PRO",
            "payment_ref": "UTR_DELTA_01",
        },
    )
    assert r_su.status_code == 201
    su_data = r_su.json()
    tenant_tok = su_data["access_token"]
    org_id = su_data["user"]["org_id"]
    req_id = su_data["payment_request_id"]
    assert su_data["user"]["workspace_status"] == "PENDING_PAYMENT_VERIFICATION"

    # Non-owner blocked from owner queue
    assert (
        api_client.get("/api/v1/owner/overview", headers={"Authorization": f"Bearer {tenant_tok}"}).status_code == 403
    )

    # Platform Owner login & approve PLAN_PRO idempotently
    r_own = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "9876543210", "password": "OwnerStrongPassword!"},
    )
    assert r_own.status_code == 200
    owner_tok = r_own.json()["access_token"]
    r_app = api_client.post(
        f"/api/v1/owner/payments/{req_id}/approve",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert r_app.status_code == 200 and r_app.json()["org_status"] == "ACTIVE"
    r_dup = api_client.post(
        f"/api/v1/owner/payments/{req_id}/approve",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert r_dup.status_code == 200 and r_dup.json()["idempotent_noop"] is True

    # Admin invites Analyst and verifies analyst cannot access admin endpoints
    r_inv = api_client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {tenant_tok}"},
        json={
            "name": "Analyst One",
            "email": "analyst@delta.test",
            "temp_password": "AnalystPassword1!",
            "role": "Analyst",
        },
    )
    assert r_inv.status_code == 201
    r_alog = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "analyst@delta.test", "password": "AnalystPassword1!"},
    )
    assert r_alog.status_code == 200
    a_tok = r_alog.json()["access_token"]
    assert api_client.get("/api/v1/admin/workspace", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 403

    # Persist EWS disposition in DB
    r_disp = api_client.post(
        "/api/v1/workspace/ews/dispositions",
        headers={"Authorization": f"Bearer {a_tok}"},
        json={"alert_id": "ALT_EWS-001_LN_TEST", "new_status": "UNDER_REVIEW", "notes": "Calling borrower"},
    )
    assert r_disp.status_code == 200 and r_disp.json()["new_status"] == "UNDER_REVIEW"

    # Webhook signature fail-closed & idempotent pass
    body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_WH_001", "notes": {"org_id": org_id, "plan_code": "LITE"}}}},
        }
    ).encode("utf-8")
    assert api_client.post("/api/v1/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": "bad"}).status_code == 400
    sig = hmac.new(b"rzp_wh_test_secret_xyz", body, hashlib.sha256).hexdigest()
    assert api_client.post("/api/v1/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sig}).status_code == 200
    r_wh_dup = api_client.post("/api/v1/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sig})
    assert r_wh_dup.status_code == 200 and r_wh_dup.json()["idempotent_noop"] is True


def test_login_rate_limiting_and_erasure_ticket(api_client: TestClient):
    for _ in range(6):
        r = api_client.post("/api/v1/auth/login", json={"identifier": "nobody@delta.test", "password": "wrong"})
        assert r.status_code == 401
    r_lock = api_client.post("/api/v1/auth/login", json={"identifier": "nobody@delta.test", "password": "wrong"})
    assert r_lock.status_code == 429

    r_er = api_client.post("/api/v1/public/privacy/erasure", json={"subject_token": "CUST_000001", "reason": "Test"})
    assert r_er.status_code == 200 and r_er.json()["ticket_id"].startswith("DEL_")


def test_byodb_sql_guard_ssrf_sqlite_and_plan_gating(api_client: TestClient):
    import sqlite3
    from services.api.app.byodb import validate_external_host, validate_readonly_query

    # Unauthenticated BYODB endpoints must fail closed (401)
    assert api_client.get("/api/v1/workspace/byodb/engines").status_code == 401
    assert api_client.post("/api/v1/workspace/byodb/connect", json={"engine": "postgresql", "database": "db"}).status_code == 401

    # Read-only SQL guard blocks writes, PRAGMA, ATTACH, multi-statements
    for bad_sql in (
        "DELETE FROM loans",
        "SELECT * FROM loans; DROP TABLE loans",
        "PRAGMA table_info(loans)",
        "ATTACH DATABASE 'x.db' AS x",
        "SELECT * INTO evil FROM loans",
    ):
        with pytest.raises(ValueError):
            validate_readonly_query("sql", "", bad_sql)

    # SSRF guard blocks loopback, private, and cloud metadata IPs in production
    for bad_host in ("localhost", "127.0.0.1", "169.254.169.254", "10.0.0.5", "db.internal"):
        with pytest.raises(ValueError):
            validate_external_host(bad_host, is_production=True)

    # Create LITE workspace and activate it via owner
    r_su = api_client.post(
        "/api/v1/auth/signup",
        json={
            "org_name": "Lite Fin",
            "admin_name": "Lite Admin",
            "admin_email": "lite@fin.test",
            "admin_password": "StrongPassword123",
            "plan_code": "LITE",
        },
    )
    tok = r_su.json()["access_token"]
    req_id = r_su.json()["payment_request_id"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # Pending workspace blocked from BYODB (403)
    assert api_client.post(
        "/api/v1/workspace/byodb/connect",
        headers=hdr,
        json={"engine": "postgresql", "host": "db.example.com", "database": "risk", "username": "u", "password": "p", "table_name": "t"},
    ).status_code == 403

    # Activate LITE workspace
    own_tok = api_client.post("/api/v1/auth/login", json={"identifier": "owner@crewis.test", "password": "OwnerStrongPassword!"}).json()["access_token"]
    api_client.post(f"/api/v1/owner/payments/{req_id}/approve", headers={"Authorization": f"Bearer {own_tok}"})

    # Plan gating: LITE allows postgresql/sqlite, blocks oracle/mssql/mongodb (403)
    engs = api_client.get("/api/v1/workspace/byodb/engines", headers=hdr).json()["engines"]
    unlocked = {e["id"]: e["unlocked"] for e in engs}
    assert unlocked["sqlite"] is True and unlocked["postgresql"] is True
    assert unlocked["oracle"] is False and unlocked["mssql"] is False and unlocked["mongodb"] is False
    assert api_client.post(
        "/api/v1/workspace/byodb/connect",
        headers=hdr,
        json={"engine": "oracle", "host": "db.example.com", "database": "ORCL", "username": "u", "password": "p", "table_name": "t"},
    ).status_code == 403

    # Real SQLite file upload & scoring in read-only mode
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_file = pathlib.Path(tf.name)
    try:
        conn = sqlite3.connect(db_file)
        try:
            conn.execute("CREATE TABLE loans (loan_id TEXT, dpd INT, outstanding_principal REAL, overdue_amount REAL)")
            conn.execute("INSERT INTO loans VALUES ('LN_SQL_1', 0, 100000, 0), ('LN_SQL_2', 45, 75000, 8000)")
            conn.commit()
        finally:
            conn.close()
        raw_sqlite = db_file.read_bytes()
    finally:
        db_file.unlink(missing_ok=True)

    r_sq = api_client.post(
        "/api/v1/workspace/byodb/sqlite",
        headers=hdr,
        files={"file": ("portfolio.db", io.BytesIO(raw_sqlite), "application/octet-stream")},
        data={"query_mode": "table", "table_name": "loans"},
    )
    assert r_sq.status_code == 200
    assert r_sq.json()["summary"]["kpis"]["total_loans"] == 2
    assert r_sq.json()["summary"]["kpis"]["eligible_pd_accounts"] == 1  # UAT-009

    # Non-SQLite header rejected
    r_bad_sq = api_client.post(
        "/api/v1/workspace/byodb/sqlite",
        headers=hdr,
        files={"file": ("fake.db", io.BytesIO(b"not a sqlite file"), "application/octet-stream")},
        data={"query_mode": "table", "table_name": "loans"},
    )
    assert r_bad_sq.status_code == 400


def test_super_admin_captcha_login_decoy_replay_and_dynamic(api_client: TestClient):
    # 1. Password-captcha mode (matches current Render env vars)
    m = api_client.get("/api/v1/owner/auth/mode")
    assert m.status_code == 200 and m.json() == {"mode": "password-captcha", "enabled": True}

    ch1 = api_client.get("/api/v1/owner/auth/challenge").json()
    assert len(ch1["question"]) in (4, 5) and ch1["challenge_token"].startswith("c2.")

    # Decoy trap: typing anything in captcha_answer always rejects with 403
    r_trap = api_client.post(
        "/api/v1/owner/auth/login",
        json={
            "username": "owner@crewis.test",
            "password": "OwnerStrongPassword!",
            "captcha_answer": "123",
            "challenge_token": ch1["challenge_token"],
        },
    )
    assert r_trap.status_code == 403 and "traitor" in r_trap.json()["detail"].lower()

    # Valid login with blank decoy succeeds
    r_ok = api_client.post(
        "/api/v1/owner/auth/login",
        json={
            "username": "owner@crewis.test",
            "password": "OwnerStrongPassword!",
            "captcha_answer": "",
            "challenge_token": ch1["challenge_token"],
        },
    )
    assert r_ok.status_code == 200 and r_ok.json()["user"]["is_owner"] is True

    # Replay of same challenge token must be rejected (401)
    r_replay = api_client.post(
        "/api/v1/owner/auth/login",
        json={
            "username": "owner@crewis.test",
            "password": "OwnerStrongPassword!",
            "captcha_answer": "",
            "challenge_token": ch1["challenge_token"],
        },
    )
    assert r_replay.status_code == 401

    # 2. Dynamic-captcha mode (OWNER_USERNAME + PREFIX<digit_sum>SUFFIX)
    with tempfile.TemporaryDirectory() as td:
        db_path = pathlib.Path(td) / "dyn.db"
        cfg = Settings(
            env="local",
            database_url=f"sqlite:///{db_path.as_posix()}",
            session_secret="dyn-secret-for-unit-tests-1234567890",
            owner_username="sudarsh_owner",
            owner_password_prefix="KV_",
            owner_password_suffix="_END",
        )
        dyn_app = create_app(settings_override=cfg)
        with TestClient(dyn_app) as c:
            assert c.get("/api/v1/owner/auth/mode").json() == {"mode": "dynamic-captcha", "enabled": True}
            ch = c.get("/api/v1/owner/auth/challenge").json()
            digit_sum = sum(int(d) for d in ch["question"])
            # Valid dynamic password + blank decoy
            r_dyn = c.post(
                "/api/v1/owner/auth/login",
                json={
                    "username": "sudarsh_owner",
                    "password": f"KV_{digit_sum}_END",
                    "captcha_answer": "",
                    "challenge_token": ch["challenge_token"],
                },
            )
            assert r_dyn.status_code == 200 and r_dyn.json()["auth_mode"] == "dynamic-captcha"

            # Wrong sum fails
            ch2 = c.get("/api/v1/owner/auth/challenge").json()
            r_bad = c.post(
                "/api/v1/owner/auth/login",
                json={
                    "username": "sudarsh_owner",
                    "password": "KV_9999_END",
                    "captcha_answer": "",
                    "challenge_token": ch2["challenge_token"],
                },
            )
            assert r_bad.status_code == 401
        dyn_app.state.engine.dispose()


