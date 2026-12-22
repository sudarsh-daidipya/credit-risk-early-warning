import pathlib
import tempfile
from unittest.mock import patch

import pandas as pd
import pytest

from app import db_connector, saas_control_plane as scp
from app.csv_analyzer import prepare_uploaded_portfolio
from app.db_connector import _validate_readonly_query


def test_csv_analyzer_scores_eligible_and_excludes_dpd30_plus():
    sample = pd.DataFrame(
        {
            "loan_id": ["LN_001", "LN_002", "LN_003"],
            "dpd": [0, 18, 45],
            "outstanding_principal": [100000, 75000, 50000],
            "overdue_amount": [0, 4500, 12000],
            "bounce_count_60d": [0, 2, 1],
        }
    )
    res = prepare_uploaded_portfolio(sample)
    assert pd.notna(res.loc[0, "risk_probability"])
    assert "EWS-001" in res.loc[1, "triggered_ews"]
    assert pd.isna(res.loc[2, "risk_probability"])
    assert res.loc[2, "risk_band"] == "Not Scored"


def test_csv_analyzer_blocks_negative_balances():
    bad = pd.DataFrame({"loan_id": ["LN_BAD"], "dpd": [-5], "outstanding_principal": [10000]})
    with pytest.raises(ValueError, match="UAT-001"):
        prepare_uploaded_portfolio(bad)


def test_csv_analyzer_blocks_missing_columns():
    incomplete = pd.DataFrame({"loan_id": ["LN_1"], "dpd": [0]})
    with pytest.raises(ValueError, match="Missing required columns"):
        prepare_uploaded_portfolio(incomplete)


def test_csv_analyzer_blocks_blank_nan_and_fractional_values():
    with pytest.raises(ValueError, match="loan_id"):
        prepare_uploaded_portfolio(pd.DataFrame({"loan_id": ["  "], "dpd": [0], "outstanding_principal": [1000]}))
    with pytest.raises(ValueError, match="integer"):
        prepare_uploaded_portfolio(pd.DataFrame({"loan_id": ["LN_1"], "dpd": [12.7], "outstanding_principal": [1000]}))
    with pytest.raises(ValueError, match="outstanding_principal"):
        prepare_uploaded_portfolio(pd.DataFrame({"loan_id": ["LN_1"], "dpd": [0], "outstanding_principal": [float("nan")]}))
    with pytest.raises(ValueError, match="overdue_amount"):
        prepare_uploaded_portfolio(
            pd.DataFrame({"loan_id": ["LN_1"], "dpd": [5], "outstanding_principal": [1000], "overdue_amount": ["abc"]})
        )


def test_csv_analyzer_handles_extreme_logit_without_overflow():
    sample = pd.DataFrame(
        {"loan_id": ["LN_EXT"], "dpd": [10], "outstanding_principal": [50000], "bounce_count_60d": [5000]}
    )
    res = prepare_uploaded_portfolio(sample)
    assert 0.0 <= float(res.loc[0, "risk_probability"]) <= 1.0


def test_byodb_readonly_sql_validator_blocks_bypasses_and_allows_valid_queries():
    assert _validate_readonly_query("Custom Read-Only SELECT", "", "SELECT\ncreated_at, updated_at\nFROM mart.dim_loan;")
    assert _validate_readonly_query("Custom Read-Only SELECT", "", "WITH x AS (SELECT 1 AS a) SELECT * FROM x")
    with pytest.raises(ValueError, match="Write or DDL"):
        _validate_readonly_query("Custom Read-Only SELECT", "", "SELECT 1; DROP TABLE x")
    with pytest.raises(ValueError, match="Write or DDL"):
        _validate_readonly_query("Custom Read-Only SELECT", "", "SELECT * FROM t WHERE 1=1 UNION SELECT 1; DROP\nTABLE t")
    with pytest.raises(ValueError, match="Write or DDL"):
        _validate_readonly_query("Custom Read-Only SELECT", "", "WITH d AS (DELETE\tFROM t) SELECT * FROM d")
    with pytest.raises(ValueError, match="Write or DDL"):
        _validate_readonly_query("Custom Read-Only SELECT", "", "SELECT /* comment */ * INTO new_tbl FROM old_tbl")
    with pytest.raises(ValueError, match="port"):
        db_connector.test_and_fetch_byodb(
            "PostgreSQL (psycopg)", "localhost", "99999", "db", "u", "p", "Table / View Name", "mart.t", ""
        )


def test_saas_control_plane_email_uniqueness_and_status_validation():
    with tempfile.TemporaryDirectory() as td:
        tmp_store = pathlib.Path(td) / "store.json"
        with (
            patch.object(scp, "CONTROL_STORE_PATH", tmp_store),
            patch("app.telegram_otp.is_telegram_configured", return_value=False),
            patch("app.razorpay_client.is_razorpay_configured", return_value=False),
        ):
            org_id, _ = scp.create_tenant_workspace(
                org_name="Alpha NBFC",
                admin_name="Alpha Admin",
                admin_email="alpha@nbfc.test",
                admin_password="password123",
                additional_seats=1,
                payment_ref="UTR001",
                auto_activate=True,
            )
            scp.invite_tenant_user(org_id, "Member (Risk)", "member@nbfc.test", "password123", "Analyst")
            with pytest.raises(ValueError, match="already registered"):
                scp.create_tenant_workspace(
                    org_name="Beta NBFC",
                    admin_name="Beta Admin",
                    admin_email="member@nbfc.test",
                    admin_password="password123",
                    additional_seats=0,
                    payment_ref="UTR002",
                    auto_activate=True,
                )
            with pytest.raises(ValueError, match="valid Admin email"):
                scp.create_tenant_workspace(
                    org_name="Bad Email Co",
                    admin_name="Admin",
                    admin_email="not-an-email",
                    admin_password="password123",
                    additional_seats=0,
                    payment_ref="UTR003",
                    auto_activate=True,
                )
            with pytest.raises(ValueError, match="Active or Suspended"):
                scp.toggle_tenant_user_status(org_id, "USR_NOPE", "Deleted")
            with pytest.raises(ValueError, match="not found"):
                scp.toggle_tenant_user_status(org_id, "USR_NOPE", "Suspended")
            # Corrupted store must not silently wipe data
            tmp_store.write_text("{corrupt json", encoding="utf-8")
            with pytest.raises(ValueError, match="corrupted"):
                scp.get_tenant(org_id)


def test_streamlit_app_footer_nav_admin_parens_and_logout_purge():
    from streamlit.testing.v1 import AppTest

    app_file = str(pathlib.Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")
    with tempfile.TemporaryDirectory() as td:
        tmp_store = pathlib.Path(td) / "store.json"
        with (
            patch.object(scp, "CONTROL_STORE_PATH", tmp_store),
            patch("app.telegram_otp.is_telegram_configured", return_value=False),
            patch("app.razorpay_client.is_razorpay_configured", return_value=False),
        ):
            at = AppTest.from_file(app_file, default_timeout=15).run()
            assert not at.exception
            at.button(key="enter_free_demo_btn").click().run()
            assert not at.exception

            # Footer Terms & Conditions navigation must not crash with widget-already-instantiated error
            at.button(key="footer_terms_btn").click().run()
            assert not at.exception
            assert at.session_state["active_tab"] == "05 Privacy, Legal & Data Rights"

            # Switch to Sign Up screen and test reserved PLATFORM_OWNER_EMAIL block
            at_esc = AppTest.from_file(app_file, default_timeout=15).run()
            at_esc.segmented_control(key="auth_screen_mode").set_value("Sign Up").run()
            at_esc.text_input(key="reg_org_name").set_value("Spoof Co")
            at_esc.text_input(key="reg_admin_name").set_value("Attacker")
            at_esc.text_input(key="reg_admin_email").set_value("sudarsh06@gmail.com")
            at_esc.text_input(key="reg_admin_pwd").set_value("password123")
            at_esc.button(key="reg_submit_btn").click().run()
            assert not at_esc.exception
            assert at_esc.session_state["auth_user"] is None
            assert any("reserved" in e.value.lower() for e in at_esc.error)

            # Register paid workspace (starts PENDING until Razorpay verification), then activate & test Admin tab
            at2 = AppTest.from_file(app_file, default_timeout=15).run()
            at2.segmented_control(key="auth_screen_mode").set_value("Sign Up").run()
            at2.text_input(key="reg_org_name").set_value("Acme (India) NBFC")
            at2.text_input(key="reg_admin_name").set_value("Test Admin")
            at2.text_input(key="reg_admin_email").set_value("admin@acme.test")
            at2.text_input(key="reg_admin_phone").set_value("9876543210")
            at2.text_input(key="reg_admin_pwd").set_value("password123")
            at2.button(key="reg_submit_btn").click().run()
            assert not at2.exception
            created_org = at2.session_state["auth_user"]["org_id"]
            assert at2.session_state["auth_user"]["tier"] == "PENDING_TENANT"

            # Activate workspace via verified Razorpay payment helper and invite user with parens
            scp.activate_tenant_plan(created_org, "LITE", payment_id="pay_TEST_01")
            at2.radio(key="sidebar_nav_radio").set_value("06 Admin & Workspace Settings").run()
            assert not at2.exception
            inv_form = at2.form("invite_user_form")
            inv_form.text_input[0].set_value("John (Risk) Doe")
            inv_form.text_input[1].set_value("john@acme.test")
            inv_form.text_input[2].set_value("temp12345")
            inv_form.form_submit_button[0].click().run()
            assert not at2.exception

            at2.button(key="set_user_susp_btn").click().run()
            assert not at2.exception
            assert any(u["status"] == "Suspended" for u in scp.list_all_tenants_and_payments()[0][0]["users"])

            # Verify EWS-001 preserved on 1..29 DPD loans with repeated bounces
            at2.session_state["tenant_uploaded_df"] = prepare_uploaded_portfolio(
                pd.DataFrame(
                    {
                        "loan_id": ["LN_BOUNCE"],
                        "dpd": [18],
                        "outstanding_principal": [100000],
                        "overdue_amount": [4500],
                        "bounce_count_60d": [3],
                    }
                )
            )
            at2.session_state["tenant_data_mode"] = "CSV_UPLOAD"
            at2.radio(key="sidebar_nav_radio").set_value("02 Early Warning Workbench").run()
            assert not at2.exception
            assert "EWS-001" in at2.dataframe[0].value["rule_id"].tolist()

            # Verify logout purges sensitive tenant RAM data
            at2.sidebar.button[0].click().run()
            assert not at2.exception
            assert "tenant_uploaded_df" not in at2.session_state
            assert at2.session_state["auth_user"] is None
