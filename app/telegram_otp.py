"""
File: app/telegram_otp.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Real Telegram Bot API OTP verification service (via httpx).
Note:    Telegram Bot API delivers messages to a user's Telegram chat_id (NOT raw SMS phone numbers).
         Users link their mobile number once by opening https://t.me/<BOT_USERNAME>?start=<phone>
         or sharing their contact with the bot; the bot resolves phone -> chat_id via getUpdates.
Security: Stores only salted SHA-256 OTP hashes with 5-min TTL, 60s resend cooldown, and 5-attempt lockout.
"""

import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Any, Dict, Optional, Tuple

import httpx

OTP_TTL_SECONDS = 300
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
TELEGRAM_API_BASE = "https://api.telegram.org"


def get_telegram_config() -> Dict[str, str]:
    """Reads Telegram Bot credentials from st.secrets['telegram'] or environment variables."""
    token = ""
    username = ""
    owner_chat_id = ""
    try:
        import streamlit as st

        tg_sec = st.secrets.get("telegram", {})
        if tg_sec:
            token = str(tg_sec.get("bot_token", "")).strip()
            username = str(tg_sec.get("bot_username", "")).strip().lstrip("@")
            owner_chat_id = str(tg_sec.get("owner_chat_id", "")).strip()
    except Exception:
        pass
    if not token:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not username:
        username = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
    if not owner_chat_id:
        owner_chat_id = os.getenv("PLATFORM_OWNER_TELEGRAM_CHAT_ID", "").strip()
    return {
        "bot_token": token,
        "bot_username": username,
        "owner_chat_id": owner_chat_id,
    }


def is_telegram_configured() -> bool:
    return bool(get_telegram_config()["bot_token"])


def normalize_phone(raw_phone: str) -> str:
    """Normalizes Indian mobile inputs (+91 88602-06506, 08860206506, etc.) to clean 10-digit string."""
    digits = re.sub(r"\D+", "", str(raw_phone or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not re.match(r"^[6-9]\d{9}$", digits):
        raise ValueError("Enter a valid 10-digit Indian mobile number (e.g., 9876543210).")
    return digits


def get_bot_start_link(phone: str) -> str:
    """Returns a deep-link so the user can link their phone to the Telegram OTP bot in one click."""
    username = get_telegram_config()["bot_username"]
    if not username:
        return ""
    norm = normalize_phone(phone)
    return f"https://t.me/{username}?start={norm}"


def generate_otp(length: int = 6) -> str:
    """Generates a cryptographically secure numeric OTP."""
    upper = 10 ** length
    return f"{secrets.randbelow(upper):0{length}d}"


def hash_otp(otp: str, salt: Optional[str] = None) -> str:
    s = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{s}:{otp.strip()}".encode("utf-8")).hexdigest()
    return f"{s}${digest}"


def verify_otp_hash(otp: str, stored_hash: str) -> bool:
    if not otp or "$" not in stored_hash:
        return False
    salt, _ = stored_hash.split("$", 1)
    candidate = hash_otp(otp, salt=salt)
    return hmac.compare_digest(candidate, stored_hash)


def create_otp_challenge(
    phone: str,
    chat_id: str,
    purpose: str = "verification",
    existing: Optional[Dict[str, Any]] = None,
    now_ts: Optional[float] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Creates a hashed OTP challenge enforcing 60s resend cooldown."""
    ts = float(now_ts if now_ts is not None else time.time())
    if existing and existing.get("phone") == phone:
        elapsed = ts - float(existing.get("sent_at", 0))
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait_s = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            raise ValueError(f"Please wait {wait_s}s before requesting another OTP.")

    otp = generate_otp(6)
    challenge = {
        "phone": phone,
        "chat_id": str(chat_id),
        "purpose": purpose,
        "otp_hash": hash_otp(otp),
        "sent_at": ts,
        "expires_at": ts + OTP_TTL_SECONDS,
        "attempts": 0,
        "verified": False,
    }
    return otp, challenge


def verify_otp_challenge(
    challenge: Optional[Dict[str, Any]],
    submitted_otp: str,
    now_ts: Optional[float] = None,
) -> Tuple[bool, str]:
    """Validates submitted OTP against expiry, attempt limit, and salted SHA-256 hash."""
    if not challenge:
        return False, "No active OTP request found. Please send an OTP first."
    if challenge.get("verified"):
        return True, "OTP already verified."

    ts = float(now_ts if now_ts is not None else time.time())
    if ts > float(challenge.get("expires_at", 0)):
        return False, "OTP expired (5-minute limit). Please request a new OTP."

    attempts = int(challenge.get("attempts", 0))
    if attempts >= OTP_MAX_ATTEMPTS:
        return False, "Maximum OTP attempts exceeded. Please request a new OTP."

    challenge["attempts"] = attempts + 1
    code_clean = re.sub(r"\s+", "", str(submitted_otp or ""))
    if not re.match(r"^\d{6}$", code_clean):
        return False, "Enter the 6-digit numeric OTP sent on Telegram."

    if verify_otp_hash(code_clean, challenge.get("otp_hash", "")):
        challenge["verified"] = True
        return True, "Telegram OTP verified successfully."

    left = max(0, OTP_MAX_ATTEMPTS - challenge["attempts"])
    return False, f"Invalid OTP. {left} attempt(s) remaining."


def lookup_chat_id_from_bot_updates(phone: str, bot_token: Optional[str] = None) -> Optional[str]:
    """Polls Telegram getUpdates to find a chat_id linked to `phone` via `/start <phone>`, message, or shared contact."""
    token = bot_token if bot_token is not None else get_telegram_config()["bot_token"]
    if not token:
        raise RuntimeError(
            "Telegram Bot Token is not configured yet. Add [telegram] bot_token and bot_username in .streamlit/secrets.toml."
        )
    target = normalize_phone(phone)

    with httpx.Client(timeout=12.0) as client:
        resp = client.get(f"{TELEGRAM_API_BASE}/bot{token}/getUpdates", params={"limit": 100})
    if resp.status_code != 200:
        raise RuntimeError(f"Telegram getUpdates failed (HTTP {resp.status_code}). Verify bot_token.")

    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error: {data.get('description', 'Unknown error')}")

    # Walk newest updates first so the latest link wins
    for upd in reversed(data.get("result", [])):
        msg = upd.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            continue

        # 1. Check shared Telegram contact phone number
        contact = msg.get("contact") or {}
        c_phone = contact.get("phone_number", "")
        if c_phone:
            try:
                if normalize_phone(c_phone) == target:
                    return str(chat_id)
            except ValueError:
                pass

        # 2. Check `/start <phone>` or plain phone text sent to bot
        txt = str(msg.get("text") or "").strip()
        if target in re.sub(r"\D+", "", txt):
            return str(chat_id)

    return None


def send_otp_via_telegram(
    chat_id: str,
    otp: str,
    purpose: str = "Verification",
    bot_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Sends a 6-digit OTP message via the official Telegram Bot API."""
    token = bot_token if bot_token is not None else get_telegram_config()["bot_token"]
    if not token:
        raise RuntimeError(
            "Telegram Bot Token is not configured yet. Add [telegram] bot_token in .streamlit/secrets.toml."
        )
    text = (
        f"🔐 *CR-EWIS {purpose} OTP*\n\n"
        f"Your 6-digit verification code is: `{otp}`\n\n"
        f"Valid for *5 minutes*. Do NOT share this code with anyone."
    )
    with httpx.Client(timeout=12.0) as client:
        resp = client.post(
            f"{TELEGRAM_API_BASE}/bot{token}/sendMessage",
            json={
                "chat_id": str(chat_id).strip(),
                "text": text,
                "parse_mode": "Markdown",
            },
        )
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200 or not data.get("ok"):
        desc = data.get("description", f"HTTP {resp.status_code}")
        raise RuntimeError(f"Telegram OTP delivery failed: {desc}")
    return data
