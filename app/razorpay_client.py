"""
File: app/razorpay_client.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Pure-Python Razorpay integration (via httpx) supporting:
         - Payment Links (with exact INR + configured GST amount in paise)
         - Orders API
         - Live server-side payment status verification
         - Constant-time HMAC-SHA256 signature verification
Security: Zero hardcoded keys; reads strictly from st.secrets["razorpay"] or environment variables.
"""

import hashlib
import hmac
import os
import secrets
from typing import Any, Dict, Tuple

import httpx

from app.pricing import PLANS, calculate_gst_breakdown

RAZORPAY_API_BASE = "https://api.razorpay.com/v1"


def get_razorpay_credentials() -> Tuple[str, str]:
    """Reads Razorpay Key ID and Key Secret from st.secrets or env without exposing secrets."""
    key_id = ""
    key_secret = ""
    try:
        import streamlit as st

        rp_sec = st.secrets.get("razorpay", {})
        if rp_sec:
            key_id = str(rp_sec.get("key_id", "")).strip()
            key_secret = str(rp_sec.get("key_secret", "")).strip()
    except Exception:
        pass
    if not key_id:
        key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    if not key_secret:
        key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    return key_id, key_secret


def is_razorpay_configured() -> bool:
    key_id, key_secret = get_razorpay_credentials()
    return bool(key_id and key_secret)


def get_razorpay_mode() -> str:
    """Returns 'TEST', 'LIVE', or 'UNCONFIGURED' based on key prefix (never reveals key)."""
    key_id, _ = get_razorpay_credentials()
    if not key_id:
        return "UNCONFIGURED"
    if key_id.startswith("rzp_live_"):
        return "LIVE"
    if key_id.startswith("rzp_test_"):
        return "TEST"
    return "CONFIGURED"


def verify_payment_signature(order_id: str, payment_id: str, signature: str, key_secret: str | None = None) -> bool:
    """Verifies Razorpay Order signature: HMAC-SHA256(order_id|payment_id, key_secret)."""
    if not order_id or not payment_id or not signature:
        return False
    secret = key_secret if key_secret is not None else get_razorpay_credentials()[1]
    if not secret:
        return False
    payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_payment_link_signature(
    payment_link_id: str,
    reference_id: str,
    payment_link_status: str,
    payment_id: str,
    signature: str,
    key_secret: str | None = None,
) -> bool:
    """Verifies Razorpay Payment Link callback signature per official Razorpay spec."""
    if not (payment_link_id and reference_id and payment_link_status and payment_id and signature):
        return False
    secret = key_secret if key_secret is not None else get_razorpay_credentials()[1]
    if not secret:
        return False
    payload = f"{payment_link_id}|{reference_id}|{payment_link_status}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def create_payment_link(
    plan_code: str,
    org_id: str,
    customer_name: str,
    customer_email: str,
    customer_phone: str = "",
    callback_url: str = "",
) -> Dict[str, Any]:
    """Creates a live Razorpay Payment Link charged in paise (including configured GST)."""
    key_id, key_secret = get_razorpay_credentials()
    if not key_id or not key_secret:
        raise RuntimeError(
            "Razorpay keys are not configured yet. Add [razorpay] key_id and key_secret in .streamlit/secrets.toml."
        )

    bill = calculate_gst_breakdown(plan_code)
    plan = PLANS[bill["plan_code"]]
    ref_id = f"CREWIS_{org_id}_{bill['plan_code']}_{secrets.token_hex(3).upper()}"[:40]

    desc_tax = (
        f" + {bill['gst_rate_pct']:g}% GST ₹{bill['gst_total_inr']:g}"
        if bill["gst_rate_pct"] > 0
        else ""
    )
    body: Dict[str, Any] = {
        "amount": bill["amount_paise"],
        "currency": "INR",
        "accept_partial": False,
        "reference_id": ref_id,
        "description": f"CR-EWIS {plan.name} (₹{bill['base_inr']:g}{desc_tax})",
        "customer": {
            "name": customer_name.strip()[:60] or "CR-EWIS User",
            "email": customer_email.strip().lower(),
        },
        "notify": {"sms": False, "email": bool(customer_email.strip())},
        "reminder_enable": False,
        "notes": {
            "org_id": org_id,
            "plan_code": bill["plan_code"],
            "base_inr": str(bill["base_inr"]),
            "gst_inr": str(bill["gst_total_inr"]),
            "total_inr": str(bill["total_inr"]),
        },
    }
    if customer_phone:
        digits = "".join(ch for ch in customer_phone if ch.isdigit())
        if len(digits) == 10:
            body["customer"]["contact"] = f"+91{digits}"
        elif len(digits) >= 11:
            body["customer"]["contact"] = f"+{digits}"

    if callback_url and callback_url.startswith("https://"):
        body["callback_url"] = callback_url
        body["callback_method"] = "get"

    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            f"{RAZORPAY_API_BASE}/payment_links",
            auth=(key_id, key_secret),
            json=body,
        )
    if resp.status_code not in (200, 201):
        try:
            err_msg = resp.json().get("error", {}).get("description", resp.text)
        except Exception:
            err_msg = f"HTTP {resp.status_code}"
        raise RuntimeError(f"Razorpay Payment Link creation failed: {err_msg}")

    data = resp.json()
    return {
        "payment_link_id": data.get("id", ""),
        "reference_id": ref_id,
        "short_url": data.get("short_url", ""),
        "status": data.get("status", "created"),
        "amount_paise": int(data.get("amount", bill["amount_paise"])),
        "bill": bill,
    }


def create_order(plan_code: str, org_id: str) -> Dict[str, Any]:
    """Creates a Razorpay Order in paise (including configured GST)."""
    key_id, key_secret = get_razorpay_credentials()
    if not key_id or not key_secret:
        raise RuntimeError("Razorpay keys are not configured yet.")

    bill = calculate_gst_breakdown(plan_code)
    receipt = f"CR_{org_id}_{bill['plan_code']}_{secrets.token_hex(2).upper()}"[:40]
    body = {
        "amount": bill["amount_paise"],
        "currency": "INR",
        "receipt": receipt,
        "notes": {"org_id": org_id, "plan_code": bill["plan_code"]},
    }
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(f"{RAZORPAY_API_BASE}/orders", auth=(key_id, key_secret), json=body)
    if resp.status_code not in (200, 201):
        try:
            err_msg = resp.json().get("error", {}).get("description", resp.text)
        except Exception:
            err_msg = f"HTTP {resp.status_code}"
        raise RuntimeError(f"Razorpay Order creation failed: {err_msg}")
    data = resp.json()
    return {"order_id": data.get("id", ""), "amount_paise": int(data.get("amount", bill["amount_paise"])), "bill": bill}


def fetch_payment_link_status(payment_link_id: str) -> Dict[str, Any]:
    """Fetches authoritative payment link status from Razorpay API."""
    key_id, key_secret = get_razorpay_credentials()
    if not key_id or not key_secret:
        raise RuntimeError("Razorpay keys are not configured yet.")
    pl_id = payment_link_id.strip()
    if not pl_id or not pl_id.startswith("plink_"):
        raise ValueError("Invalid Razorpay Payment Link ID (expected format: plink_...).")

    with httpx.Client(timeout=15.0) as client:
        resp = client.get(f"{RAZORPAY_API_BASE}/payment_links/{pl_id}", auth=(key_id, key_secret))
    if resp.status_code != 200:
        try:
            err_msg = resp.json().get("error", {}).get("description", resp.text)
        except Exception:
            err_msg = f"HTTP {resp.status_code}"
        raise RuntimeError(f"Razorpay status check failed: {err_msg}")

    data = resp.json()
    payments = data.get("payments") or []
    payment_id = payments[-1].get("payment_id", "") if payments else ""
    return {
        "payment_link_id": data.get("id", pl_id),
        "reference_id": data.get("reference_id", ""),
        "status": str(data.get("status", "")).lower(),
        "amount_paid_paise": int(data.get("amount_paid", 0) or 0),
        "amount_paise": int(data.get("amount", 0) or 0),
        "payment_id": payment_id,
        "notes": data.get("notes") or {},
    }
