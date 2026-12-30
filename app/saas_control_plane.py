"""
File: app/saas_control_plane.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Multi-Tenant SaaS Control Plane managing Tenant Isolation (org_id), RBAC Users,
         Seat Quotas (Plans: Test ₹50 / Lite ₹500 / Pro ₹1,499 + ₹100/Additional Seat),
         Payment Verification, and Workspace Branding.
Security: Zero hardcoded passwords or pre-filled accounts; uses salted PBKDF2-SHA256 hashes.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.pricing import PLANS, calculate_gst_breakdown
from app.telegram_otp import normalize_phone

CONTROL_STORE_PATH = Path(
    os.getenv("SAAS_CONTROL_STORE_PATH", "").strip()
    or (Path(__file__).resolve().parent.parent / "data" / "saas_control_plane.json")
)
_STORE_LOCK = threading.Lock()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ADMIN_BASE_FEE_INR = 500
ADDITIONAL_USER_FEE_INR = 100


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def hash_password(password: str, salt: Optional[str] = None) -> str:
    s = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 120_000)
    return f"{s}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt, _ = stored_hash.split("$", 1)
    candidate = hash_password(password, salt=salt)
    return hmac.compare_digest(candidate, stored_hash)


def _load_store() -> Dict[str, Any]:
    with _STORE_LOCK:
        if not CONTROL_STORE_PATH.exists():
            return {"tenants": {}, "payment_requests": []}
        try:
            with open(CONTROL_STORE_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                data.setdefault("tenants", {})
                data.setdefault("payment_requests", [])
                return data
        except json.JSONDecodeError as exc:
            raise ValueError(f"Tenant control store is corrupted and cannot be read safely: {exc}") from exc


def _save_store(data: Dict[str, Any]) -> None:
    with _STORE_LOCK:
        CONTROL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(CONTROL_STORE_PATH.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, CONTROL_STORE_PATH)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise


def calculate_workspace_total_inr(additional_seats: int) -> int:
    seats = max(0, int(additional_seats))
    return ADMIN_BASE_FEE_INR + (seats * ADDITIONAL_USER_FEE_INR)


def create_tenant_workspace(
    org_name: str,
    admin_name: str,
    admin_email: str,
    admin_password: str,
    additional_seats: int = 0,
    payment_ref: str = "",
    auto_activate: bool = False,
    phone: str = "",
    telegram_chat_id: str = "",
    plan_code: str = "LITE",
) -> Tuple[str, Dict[str, Any]]:
    """Registers a new isolated tenant workspace (org_id) with optional phone, Telegram link, and plan."""
    org_clean = org_name.strip()
    admin_clean = admin_name.strip()
    email_clean = admin_email.strip().lower()
    ref_clean = payment_ref.strip() or "PENDING_RAZORPAY"
    add_seats = max(0, int(additional_seats))
    plan_key = str(plan_code or "LITE").strip().upper()
    if plan_key not in PLANS:
        plan_key = "LITE"

    phone_clean = normalize_phone(phone) if phone.strip() else ""

    if not org_clean or not admin_clean or not email_clean or not admin_password:
        raise ValueError("Organization Name, Admin Name, Email, and Password are required.")
    if not _EMAIL_RE.match(email_clean):
        raise ValueError("Enter a valid Admin email address (e.g., admin@yourcompany.com).")
    if len(admin_password) < 8:
        raise ValueError("Admin password must be at least 8 characters long.")
    if auto_activate and not payment_ref.strip():
        raise ValueError("Enter a valid payment reference ID to activate.")

    store = _load_store()
    for t in store["tenants"].values():
        if t.get("admin_email") == email_clean:
            raise ValueError("An organization workspace is already registered under this Admin email.")
        for u in t.get("users", []):
            if u.get("email") == email_clean:
                raise ValueError("This email is already registered in an existing workspace.")
            if phone_clean and u.get("phone") == phone_clean:
                raise ValueError("This mobile number is already registered in an existing workspace.")

    plan_spec = PLANS[plan_key]
    bill = calculate_gst_breakdown(plan_key)
    org_id = f"ORG_{secrets.token_hex(4).upper()}"
    total_seats = max(1 + add_seats, plan_spec.included_seats)
    status = "ACTIVE" if auto_activate else "PENDING_PAYMENT_VERIFICATION"
    expires_at = (
        (datetime.now(timezone.utc) + timedelta(days=plan_spec.duration_days)).strftime("%Y-%m-%d %H:%M:%S UTC")
        if auto_activate
        else ""
    )

    tenant_record = {
        "org_id": org_id,
        "org_name": org_clean,
        "desk_title": f"{org_clean} - Credit Risk & EWS Command Center",
        "admin_name": admin_clean,
        "admin_email": email_clean,
        "admin_phone": phone_clean,
        "status": status,
        "plan_code": plan_key,
        "plan_name": plan_spec.name,
        "plan_expires_at": expires_at,
        "purchased_seats": total_seats,
        "additional_seats": add_seats,
        "total_billed_inr": bill["total_inr"] if auto_activate else 0.0,
        "base_amount_inr": bill["base_inr"],
        "gst_amount_inr": bill["gst_total_inr"],
        "payment_ref": ref_clean,
        "created_at": _now_utc(),
        "users": [
            {
                "user_id": f"USR_{secrets.token_hex(3).upper()}",
                "name": admin_clean,
                "email": email_clean,
                "phone": phone_clean,
                "telegram_chat_id": str(telegram_chat_id).strip(),
                "password_hash": hash_password(admin_password),
                "role": "Workspace Admin",
                "status": "Active",
                "created_at": _now_utc(),
            }
        ],
    }

    store["tenants"][org_id] = tenant_record
    store["payment_requests"].insert(
        0,
        {
            "request_id": f"PAY_{secrets.token_hex(3).upper()}",
            "org_id": org_id,
            "org_name": org_clean,
            "admin_email": email_clean,
            "request_type": f"PLAN_{plan_key}",
            "plan_code": plan_key,
            "seats_added": total_seats,
            "base_inr": bill["base_inr"],
            "gst_inr": bill["gst_total_inr"],
            "amount_inr": bill["total_inr"],
            "payment_ref": ref_clean,
            "status": "APPROVED" if auto_activate else "PENDING",
            "submitted_at": _now_utc(),
        },
    )
    _save_store(store)
    return org_id, tenant_record


def _build_session_payload(org_id: str, tenant: Dict[str, Any], usr: Dict[str, Any], provider: str) -> Dict[str, Any]:
    return {
        "tier": "PAID_TENANT" if tenant.get("status") == "ACTIVE" else "PENDING_TENANT",
        "org_id": org_id,
        "org_name": tenant["org_name"],
        "desk_title": tenant.get("desk_title", tenant["org_name"]),
        "workspace_status": tenant.get("status", "PENDING_PAYMENT_VERIFICATION"),
        "plan_code": tenant.get("plan_code", "LITE"),
        "plan_name": tenant.get("plan_name", "Lite Plan"),
        "plan_expires_at": tenant.get("plan_expires_at", ""),
        "user_id": usr["user_id"],
        "name": usr["name"],
        "email": usr["email"],
        "phone": usr.get("phone", ""),
        "telegram_chat_id": usr.get("telegram_chat_id", ""),
        "role": usr["role"],
        "auth_provider": provider,
    }


def authenticate_tenant_user(identifier: str, password: str) -> Optional[Dict[str, Any]]:
    """Authenticates a user by email OR 10-digit mobile number against isolated tenant records."""
    ident_raw = identifier.strip()
    if not ident_raw or not password:
        return None
    email_clean = ident_raw.lower()
    phone_clean = ""
    if "@" not in ident_raw:
        try:
            phone_clean = normalize_phone(ident_raw)
        except ValueError:
            return None

    store = _load_store()
    for org_id, tenant in store["tenants"].items():
        for usr in tenant.get("users", []):
            matched = (usr.get("email") == email_clean) or (phone_clean and usr.get("phone") == phone_clean)
            if matched:
                if usr.get("status") != "Active":
                    raise ValueError("This user seat is currently Suspended by the Workspace Admin.")
                if not verify_password(password, usr.get("password_hash", "")):
                    return None
                return _build_session_payload(org_id, tenant, usr, "Email/Phone Password")
    return None


def find_user_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    """Finds a registered user session payload by normalized mobile number (for Telegram OTP Login)."""
    phone_clean = normalize_phone(phone)
    store = _load_store()
    for org_id, tenant in store["tenants"].items():
        for usr in tenant.get("users", []):
            if usr.get("phone") == phone_clean:
                if usr.get("status") != "Active":
                    raise ValueError("This user seat is currently Suspended by the Workspace Admin.")
                return _build_session_payload(org_id, tenant, usr, "Telegram OTP")
    return None


def link_telegram_chat_id(phone: str, chat_id: str) -> bool:
    """Stores a verified Telegram chat_id for a user matched by phone number."""
    phone_clean = normalize_phone(phone)
    store = _load_store()
    updated = False
    for tenant in store["tenants"].values():
        for usr in tenant.get("users", []):
            if usr.get("phone") == phone_clean:
                usr["telegram_chat_id"] = str(chat_id).strip()
                updated = True
    if updated:
        _save_store(store)
    return updated


def activate_tenant_plan(
    org_id: str,
    plan_code: str,
    payment_id: str,
    payment_link_id: str = "",
    gateway: str = "RAZORPAY",
) -> Dict[str, Any]:
    """Activates or upgrades a tenant plan after verified Razorpay payment (idempotent per payment_id)."""
    plan_key = str(plan_code).strip().upper()
    if plan_key not in PLANS:
        raise ValueError(f"Invalid plan code: {plan_code}")
    plan_spec = PLANS[plan_key]
    bill = calculate_gst_breakdown(plan_key)

    store = _load_store()
    tenant = store["tenants"].get(org_id)
    if not tenant:
        raise ValueError("Workspace not found.")

    # Idempotency check: do not double-bill or double-extend same payment_id
    for req in store["payment_requests"]:
        if payment_id and req.get("payment_ref") == payment_id and req.get("status") == "APPROVED":
            return tenant

    tenant["status"] = "ACTIVE"
    tenant["plan_code"] = plan_key
    tenant["plan_name"] = plan_spec.name
    tenant["purchased_seats"] = max(int(tenant.get("purchased_seats", 1)), plan_spec.included_seats)
    tenant["total_billed_inr"] = round(float(tenant.get("total_billed_inr", 0.0)) + bill["total_inr"], 2)
    tenant["payment_ref"] = payment_id or payment_link_id
    tenant["plan_expires_at"] = (
        datetime.now(timezone.utc) + timedelta(days=plan_spec.duration_days)
    ).strftime("%Y-%m-%d %H:%M:%S UTC")

    store["payment_requests"].insert(
        0,
        {
            "request_id": f"RZP_{secrets.token_hex(3).upper()}",
            "org_id": org_id,
            "org_name": tenant["org_name"],
            "admin_email": tenant["admin_email"],
            "request_type": f"PLAN_{plan_key}",
            "plan_code": plan_key,
            "gateway": gateway,
            "payment_link_id": payment_link_id,
            "seats_added": plan_spec.included_seats,
            "base_inr": bill["base_inr"],
            "gst_inr": bill["gst_total_inr"],
            "amount_inr": bill["total_inr"],
            "payment_ref": payment_id or payment_link_id,
            "status": "APPROVED",
            "submitted_at": _now_utc(),
            "approved_at": _now_utc(),
        },
    )
    _save_store(store)
    return tenant


def resolve_google_oidc_user(email: str, name: str) -> Dict[str, Any]:
    """Maps a Google OAuth/OIDC verified email to their Paid Tenant Workspace or Free Demo Tier."""
    email_clean = email.strip().lower()
    display_name = name.strip() or email_clean.split("@")[0]
    store = _load_store()

    for org_id, tenant in store["tenants"].items():
        for usr in tenant.get("users", []):
            if usr.get("email") == email_clean:
                if usr.get("status") != "Active":
                    raise ValueError("Your seat in this workspace is currently Suspended.")
                return _build_session_payload(org_id, tenant, usr, "Google Sign-In")

    # Default Google-authenticated user without an active paid org enters isolated Free Demo Mode
    return {
        "tier": "FREE_DEMO",
        "org_id": f"DEMO_{secrets.token_hex(3).upper()}",
        "org_name": "Free Evaluation Sandbox",
        "desk_title": "CR-EWIS Free Synthetic Demo Sandbox",
        "workspace_status": "FREE_DEMO",
        "user_id": f"GOOGLE_{secrets.token_hex(3).upper()}",
        "name": display_name,
        "email": email_clean,
        "role": "Demo Evaluator",
        "auth_provider": "Google Sign-In",
    }


def get_tenant(org_id: str) -> Optional[Dict[str, Any]]:
    store = _load_store()
    return store["tenants"].get(org_id)


def update_workspace_branding(org_id: str, new_org_name: str, new_desk_title: str) -> Dict[str, Any]:
    store = _load_store()
    tenant = store["tenants"].get(org_id)
    if not tenant:
        raise ValueError("Workspace not found.")
    if new_org_name.strip():
        tenant["org_name"] = new_org_name.strip()
    if new_desk_title.strip():
        tenant["desk_title"] = new_desk_title.strip()
    _save_store(store)
    return tenant


def invite_tenant_user(
    org_id: str,
    name: str,
    email: str,
    temp_password: str,
    role: str,
) -> Dict[str, Any]:
    """Creates a new user within org_id while strictly enforcing purchased seat quota."""
    if role not in ("Analyst", "Manager", "Auditor"):
        raise ValueError("Role must be Analyst, Manager, or Auditor.")
    name_clean = name.strip()
    email_clean = email.strip().lower()
    if not name_clean or not email_clean or not temp_password:
        raise ValueError("Name, Email, and Temporary Password are required.")
    if not _EMAIL_RE.match(email_clean):
        raise ValueError("Enter a valid team member email address (e.g., user@yourcompany.com).")
    if len(temp_password) < 8:
        raise ValueError("Temporary password must be at least 8 characters.")

    store = _load_store()
    tenant = store["tenants"].get(org_id)
    if not tenant:
        raise ValueError("Workspace not found.")
    if tenant.get("status") != "ACTIVE":
        raise ValueError("Workspace must be ACTIVE before inviting team members.")

    users = tenant.get("users", [])
    purchased = int(tenant.get("purchased_seats", 1))
    if len(users) >= purchased:
        raise ValueError(
            f"Seat quota reached ({len(users)} / {purchased} seats used). Purchase +1 User Seat (₹100) first."
        )

    for t in store["tenants"].values():
        for u in t.get("users", []):
            if u.get("email") == email_clean:
                raise ValueError("This email is already registered in a workspace.")

    users.append(
        {
            "user_id": f"USR_{secrets.token_hex(3).upper()}",
            "name": name_clean,
            "email": email_clean,
            "password_hash": hash_password(temp_password),
            "role": role,
            "status": "Active",
            "created_at": _now_utc(),
        }
    )
    tenant["users"] = users
    _save_store(store)
    return tenant


def toggle_tenant_user_status(org_id: str, user_id: str, new_status: str) -> Dict[str, Any]:
    if new_status not in ("Active", "Suspended"):
        raise ValueError("Status must be Active or Suspended.")
    store = _load_store()
    tenant = store["tenants"].get(org_id)
    if not tenant:
        raise ValueError("Workspace not found.")
    found = False
    for u in tenant.get("users", []):
        if u["user_id"] == user_id:
            if u["role"] == "Workspace Admin":
                raise ValueError("The primary Workspace Admin seat cannot be suspended.")
            u["status"] = new_status
            found = True
            break
    if not found:
        raise ValueError(f"User ID '{user_id}' not found in workspace '{org_id}'.")
    _save_store(store)
    return tenant


def request_additional_seats(org_id: str, extra_seats: int, payment_ref: str, auto_approve: bool = False) -> Dict[str, Any]:
    seats_add = max(1, int(extra_seats))
    ref_clean = payment_ref.strip()
    if not ref_clean:
        raise ValueError("Enter a valid UPI / Payment Reference ID to add seats.")

    store = _load_store()
    tenant = store["tenants"].get(org_id)
    if not tenant:
        raise ValueError("Workspace not found.")
    if auto_approve and tenant.get("status") != "ACTIVE":
        raise ValueError("Workspace must be ACTIVE before crediting additional seats automatically.")

    fee = seats_add * ADDITIONAL_USER_FEE_INR
    if auto_approve:
        tenant["purchased_seats"] = int(tenant.get("purchased_seats", 1)) + seats_add
        tenant["additional_seats"] = int(tenant.get("additional_seats", 0)) + seats_add
        tenant["total_billed_inr"] = round(float(tenant.get("total_billed_inr", 0.0)) + fee, 2)

    store["payment_requests"].insert(
        0,
        {
            "request_id": f"PAY_{secrets.token_hex(3).upper()}",
            "org_id": org_id,
            "org_name": tenant["org_name"],
            "admin_email": tenant["admin_email"],
            "request_type": "ADD_USER_SEATS",
            "seats_added": seats_add,
            "amount_inr": fee,
            "payment_ref": ref_clean,
            "status": "APPROVED" if auto_approve else "PENDING",
            "submitted_at": _now_utc(),
        },
    )
    _save_store(store)
    return tenant


def list_all_tenants_and_payments() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    store = _load_store()
    return list(store["tenants"].values()), list(store["payment_requests"])


def approve_payment_request(request_id: str) -> None:
    """Platform Owner approval action: activates workspace or credits purchased user seats."""
    store = _load_store()
    target_req = None
    for req in store["payment_requests"]:
        if req["request_id"] == request_id:
            target_req = req
            break
    if not target_req or target_req["status"] == "APPROVED":
        return

    tenant = store["tenants"].get(target_req["org_id"])
    if tenant:
        req_type = str(target_req.get("request_type", "")).upper()
        if req_type == "NEW_WORKSPACE" or req_type.startswith("PLAN_"):
            plan_key = str(target_req.get("plan_code") or req_type.replace("PLAN_", "") or tenant.get("plan_code", "LITE")).strip().upper()
            if plan_key not in PLANS:
                plan_key = "LITE"
            plan_spec = PLANS[plan_key]
            tenant["status"] = "ACTIVE"
            tenant["plan_code"] = plan_key
            tenant["plan_name"] = plan_spec.name
            tenant["purchased_seats"] = max(int(tenant.get("purchased_seats", 1)), plan_spec.included_seats)
            tenant["plan_expires_at"] = (
                datetime.now(timezone.utc) + timedelta(days=plan_spec.duration_days)
            ).strftime("%Y-%m-%d %H:%M:%S UTC")
            tenant["payment_ref"] = target_req.get("payment_ref", tenant.get("payment_ref", ""))
            req_amt = float(target_req.get("amount_inr", 0.0))
            tenant["total_billed_inr"] = round(float(tenant.get("total_billed_inr", 0.0)) + req_amt, 2)
        elif req_type == "ADD_USER_SEATS":
            add_n = int(target_req["seats_added"])
            tenant["purchased_seats"] = int(tenant.get("purchased_seats", 1)) + add_n
            tenant["additional_seats"] = int(tenant.get("additional_seats", 0)) + add_n
            tenant["total_billed_inr"] = round(
                float(tenant.get("total_billed_inr", 0.0)) + float(target_req["amount_inr"]), 2
            )

    target_req["status"] = "APPROVED"
    target_req["approved_at"] = _now_utc()
    _save_store(store)