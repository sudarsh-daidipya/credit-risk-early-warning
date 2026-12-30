"""
File: tests/test_billing_and_otp.py
Purpose: Automated regression tests for GST pricing, Razorpay client & signature verification,
         Telegram OTP hashing/cooldown/lockout/delivery, Super Admin free access protections,
         and full Streamlit UI flows (Corner Demo, Overview, Pricing, Login/SignUp split).
"""

import hashlib
import hmac
import pathlib
import tempfile
import time
from unittest.mock import MagicMock, patch

import pytest

from app import razorpay_client as rp
from app import saas_control_plane as scp
from app import telegram_otp as tg
from app.pricing import GST_RATE_PCT, PLANS, calculate_gst_breakdown

APP_FILE = str(pathlib.Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


def test_gst_pricing_breakdowns_exact_paise():
    # Default billing is flat (0% GST until GSTIN is registered)
    assert GST_RATE_PCT == 0.0

    test_b = calculate_gst_breakdown("TEST")
    assert test_b["base_inr"] == 50.0
    assert test_b["gst_total_inr"] == 0.0
    assert test_b["total_inr"] == 50.0
    assert test_b["amount_paise"] == 5000

    lite_b = calculate_gst_breakdown("LITE")
    assert lite_b["base_inr"] == 500.0
    assert lite_b["gst_total_inr"] == 0.0
    assert lite_b["total_inr"] == 500.0
    assert lite_b["amount_paise"] == 50000

    pro_b = calculate_gst_breakdown("PRO")
    assert pro_b["base_inr"] == 1499.0
    assert pro_b["total_inr"] == 1499.0
    assert pro_b["amount_paise"] == 149900

    # Verify 18% GST calculation still works accurately whenever re-enabled
    lite_gst = calculate_gst_breakdown("LITE", gst_rate_pct=18.0)
    assert lite_gst["cgst_inr"] == 45.0 and lite_gst["sgst_inr"] == 45.0
    assert lite_gst["total_inr"] == 590.0 and lite_gst["amount_paise"] == 59000

    with pytest.raises(ValueError, match="Unknown plan"):
        calculate_gst_breakdown("INVALID")


def test_razorpay_hmac_signature_and_mocked_payment_link():
    secret = "rzp_test_secret_123"
    order_id = "order_ABC123"
    payment_id = "pay_XYZ789"
    valid_sig = hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()

    assert rp.verify_payment_signature(order_id, payment_id, valid_sig, key_secret=secret) is True
    assert rp.verify_payment_signature(order_id, payment_id, "tampered", key_secret=secret) is False

    pl_id, ref_id, status = "plink_123", "REF_01", "paid"
    valid_pl_sig = hmac.new(
        secret.encode(), f"{pl_id}|{ref_id}|{status}|{payment_id}".encode(), hashlib.sha256
    ).hexdigest()
    assert rp.verify_payment_link_signature(pl_id, ref_id, status, payment_id, valid_pl_sig, key_secret=secret) is True
    assert rp.verify_payment_link_signature(pl_id, ref_id, "created", payment_id, valid_pl_sig, key_secret=secret) is False

    # Unconfigured must fail cleanly (never silently fake payment)
    with patch.object(rp, "get_razorpay_credentials", return_value=("", "")):
        with pytest.raises(RuntimeError, match="not configured"):
            rp.create_payment_link("LITE", "ORG_1", "User", "u@example.com")

    # Mocked Payment Link creation sends exact GST-inclusive paise amount
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "plink_TEST", "short_url": "https://rzp.io/i/test", "status": "created", "amount": 50000}
    with (
        patch.object(rp, "get_razorpay_credentials", return_value=("rzp_test_key", "rzp_test_sec")),
        patch("app.razorpay_client.httpx.Client") as mock_client_cls,
    ):
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.return_value = mock_resp
        out = rp.create_payment_link("LITE", "ORG_1", "Demo User", "u@example.com", "9876543210")
        assert out["payment_link_id"] == "plink_TEST"
        assert out["amount_paise"] == 50000
        sent_json = mock_client.post.call_args.kwargs["json"]
        assert sent_json["amount"] == 50000
        assert sent_json["customer"]["contact"] == "+919876543210"

    # Mocked status check
    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {
        "id": "plink_TEST",
        "reference_id": "REF",
        "status": "paid",
        "amount_paid": 59000,
        "amount": 59000,
        "payments": [{"payment_id": "pay_OK"}],
        "notes": {"org_id": "ORG_1", "plan_code": "LITE"},
    }
    with (
        patch.object(rp, "get_razorpay_credentials", return_value=("rzp_test_key", "rzp_test_sec")),
        patch("app.razorpay_client.httpx.Client") as mock_client_cls,
    ):
        mock_client_cls.return_value.__enter__.return_value.get.return_value = status_resp
        info = rp.fetch_payment_link_status("plink_TEST")
        assert info["status"] == "paid"
        assert info["payment_id"] == "pay_OK"


def test_telegram_otp_normalization_challenge_and_mocked_delivery():
    assert tg.normalize_phone("+91 88602-06506") == "8860206506"
    assert tg.normalize_phone("08860206506") == "8860206506"
    assert tg.normalize_phone("8860206506") == "8860206506"
    with pytest.raises(ValueError, match="10-digit"):
        tg.normalize_phone("12345")

    t0 = time.time()
    otp, ch = tg.create_otp_challenge("9876543210", "555111", purpose="Login", now_ts=t0)
    assert len(otp) == 6 and otp.isdigit()
    # Plaintext OTP must never be stored in challenge
    assert otp not in str(ch)

    # Resend cooldown enforced
    with pytest.raises(ValueError, match="wait"):
        tg.create_otp_challenge("9876543210", "555111", existing=ch, now_ts=t0 + 10)

    # Wrong OTP decrements attempts
    ok, msg = tg.verify_otp_challenge(ch, "000000" if otp != "000000" else "111111", now_ts=t0 + 5)
    assert ok is False and "attempt" in msg.lower()

    # Correct OTP succeeds
    ok, msg = tg.verify_otp_challenge(ch, otp, now_ts=t0 + 10)
    assert ok is True

    # Expiry check
    _, ch_exp = tg.create_otp_challenge("9876543210", "555111", now_ts=t0)
    ok, msg = tg.verify_otp_challenge(ch_exp, "123456", now_ts=t0 + tg.OTP_TTL_SECONDS + 1)
    assert ok is False and "expired" in msg.lower()

    # Lockout after 5 wrong attempts
    otp_lk, ch_lk = tg.create_otp_challenge("9876543210", "555111", now_ts=t0)
    wrong = "000000" if otp_lk != "000000" else "111111"
    for _ in range(tg.OTP_MAX_ATTEMPTS):
        tg.verify_otp_challenge(ch_lk, wrong, now_ts=t0 + 5)
    ok, msg = tg.verify_otp_challenge(ch_lk, otp_lk, now_ts=t0 + 6)
    assert ok is False and "maximum" in msg.lower()

    # Mocked getUpdates resolves both /start <phone> and contact share
    upd_resp = MagicMock()
    upd_resp.status_code = 200
    upd_resp.json.return_value = {
        "ok": True,
        "result": [
            {"message": {"chat": {"id": 998877}, "text": "/start 9876543210"}},
            {"message": {"chat": {"id": 445566}, "contact": {"phone_number": "+919123456789"}}},
        ],
    }
    with patch("app.telegram_otp.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.get.return_value = upd_resp
        assert tg.lookup_chat_id_from_bot_updates("9876543210", bot_token="tok") == "998877"
        assert tg.lookup_chat_id_from_bot_updates("9123456789", bot_token="tok") == "445566"


def test_saas_plan_activation_phone_login_and_idempotency():
    with tempfile.TemporaryDirectory() as td:
        tmp_store = pathlib.Path(td) / "store.json"
        with patch.object(scp, "CONTROL_STORE_PATH", tmp_store):
            org_id, rec = scp.create_tenant_workspace(
                org_name="FinServe Test",
                admin_name="Test Owner",
                admin_email="owner@finserve.test",
                admin_password="password123",
                phone="9876543210",
                telegram_chat_id="123456",
                plan_code="TEST",
                auto_activate=False,
            )
            assert rec["status"] == "PENDING_PAYMENT_VERIFICATION"

            # Activate via verified Razorpay payment idempotently
            t1 = scp.activate_tenant_plan(org_id, "LITE", payment_id="pay_SAME", payment_link_id="plink_1")
            assert t1["status"] == "ACTIVE"
            assert t1["plan_code"] == "LITE"
            assert t1["purchased_seats"] == PLANS["LITE"].included_seats
            assert t1["total_billed_inr"] == 500.0

            # Duplicate call with same payment_id must NOT double-bill
            t2 = scp.activate_tenant_plan(org_id, "LITE", payment_id="pay_SAME", payment_link_id="plink_1")
            assert t2["total_billed_inr"] == 500.0

            # Login using mobile number works
            sess = scp.authenticate_tenant_user("+91 98765-43210", "password123")
            assert sess is not None and sess["org_id"] == org_id and sess["tier"] == "PAID_TENANT"

            # find_user_by_phone returns telegram_chat_id
            by_ph = scp.find_user_by_phone("9876543210")
            assert by_ph is not None and by_ph["telegram_chat_id"] == "123456"

            # Google OAuth resolution preserves plan metadata and phone for paid tenants
            g_sess = scp.resolve_google_oidc_user("owner@finserve.test", "Test Owner")
            assert g_sess["tier"] == "PAID_TENANT"
            assert g_sess["plan_code"] == "LITE"
            assert g_sess["plan_name"] == PLANS["LITE"].name
            assert g_sess["phone"] == "9876543210"


def test_approve_payment_request_activates_plan_and_adds_exact_amount():
    with tempfile.TemporaryDirectory() as td:
        tmp_store = pathlib.Path(td) / "store.json"
        with patch.object(scp, "CONTROL_STORE_PATH", tmp_store):
            org_id, rec = scp.create_tenant_workspace(
                org_name="Manual Approve NBFC",
                admin_name="Manual Admin",
                admin_email="manual@nbfc.test",
                admin_password="password123",
                plan_code="PRO",
                payment_ref="UTR_MANUAL_01",
                auto_activate=False,
            )
            assert rec["status"] == "PENDING_PAYMENT_VERIFICATION"
            assert rec["total_billed_inr"] == 0.0

            _, payments = scp.list_all_tenants_and_payments()
            req = next(p for p in payments if p["org_id"] == org_id)
            assert req["request_type"] == "PLAN_PRO"
            assert req["status"] == "PENDING"

            scp.approve_payment_request(req["request_id"])
            approved_tenant = scp.get_tenant(org_id)
            assert approved_tenant["status"] == "ACTIVE"
            assert approved_tenant["plan_code"] == "PRO"
            assert approved_tenant["purchased_seats"] == PLANS["PRO"].included_seats
            assert approved_tenant["plan_expires_at"] != ""
            assert approved_tenant["total_billed_inr"] == 1499.0

            # Duplicate approval must be a no-op
            scp.approve_payment_request(req["request_id"])
            assert scp.get_tenant(org_id)["total_billed_inr"] == 1499.0

            # Adding 2 extra seats credits exactly 2 * ADDITIONAL_USER_FEE_INR (no stale 200 base)
            scp.request_additional_seats(org_id, 2, "UTR_SEATS_02", auto_approve=True)
            updated = scp.get_tenant(org_id)
            assert updated["purchased_seats"] == PLANS["PRO"].included_seats + 2
            assert updated["total_billed_inr"] == 1499.0 + (2 * scp.ADDITIONAL_USER_FEE_INR)


def test_streamlit_auth_split_corner_demo_overview_pricing_and_super_admin():
    from streamlit.testing.v1 import AppTest

    with tempfile.TemporaryDirectory() as td:
        tmp_store = pathlib.Path(td) / "store.json"
        with patch.object(scp, "CONTROL_STORE_PATH", tmp_store):
            # 1. Corner Demo button lands on "00 What This App Does" & Pricing page works in both themes
            at = AppTest.from_file(APP_FILE, default_timeout=15).run()
            assert not at.exception
            at.button(key="enter_free_demo_btn").click().run()
            assert not at.exception
            assert at.session_state["active_tab"] == "00 What This App Does"

            at.radio(key="sidebar_nav_radio").set_value("07 Pricing & Plans").run()
            assert not at.exception
            # Verify flat pricing table shows 50 / 500 / 1499
            gst_df = at.dataframe[0].value
            totals = set(gst_df["Total Payable (INR)"].tolist())
            assert totals == {50.0, 500.0, 1499.0}

            # Clicking "Sign Up - Lite Plan" takes user cleanly to Sign Up screen with LITE pre-selected
            at.button(key="plan_demo_cta_LITE").click().run()
            assert not at.exception
            assert at.session_state["auth_screen_mode"] == "Sign Up"

            # 2. Reserved Super Admin email & phone must be blocked on public Sign Up
            at.text_input(key="reg_org_name").set_value("Spoof Co")
            at.text_input(key="reg_admin_name").set_value("Spoof")
            at.text_input(key="reg_admin_email").set_value("someone@example.com")
            at.text_input(key="reg_admin_phone").set_value("8860206506")
            at.text_input(key="reg_admin_pwd").set_value("password123")
            at.button(key="reg_submit_btn").click().run()
            assert not at.exception
            assert at.session_state["auth_user"] is None
            assert any("reserved" in e.value.lower() for e in at.error)

            # 3. Super Admin logging in via phone 8860206506 gets FREE unlimited Platform Owner portal
            with patch("streamlit.secrets", {"super_admin": {"email": "sudarsh06@gmail.com", "phone": "8860206506", "password": "OwnerStrongPassword!", "name": "Sudarsh Daidipya"}}):
                at_sa = AppTest.from_file(APP_FILE, default_timeout=15).run()
                at_sa.text_input(key="saas_login_email").set_value("8860206506")
                at_sa.text_input(key="saas_login_pwd").set_value("OwnerStrongPassword!")
                at_sa.checkbox(key="saas_login_21_chk").check()
                at_sa.button(key="saas_login_submit").click().run()
                assert not at_sa.exception
                assert at_sa.session_state["auth_user"]["role"] == "Platform Owner"
                assert at_sa.session_state["auth_user"]["tier"] == "PAID_TENANT"
                at_sa.radio(key="sidebar_nav_radio").set_value("06 Admin & Workspace Settings").run()
                assert not at_sa.exception
                at_sa.radio(key="sidebar_nav_radio").set_value("07 Pricing & Plans").run()
                assert not at_sa.exception
