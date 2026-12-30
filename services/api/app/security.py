"""Security helpers: signed HMAC sessions, PBKDF2 passwords, DB rate limits."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import HTTPException, Request, status
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.saas_control_plane import hash_password, verify_password
from services.api.app.models import LoginRateLimit, UsedChallenge

SESSION_TTL_SEC = 12 * 3600
CHALLENGE_TTL_SEC = 180
_CHALLENGE_DOMAIN = b"crewis-owner-challenge-v1"
RATE_LIMIT_MAX_ATTEMPTS = 6
RATE_LIMIT_WINDOW_SEC = 600
RATE_LIMIT_LOCK_SEC = 900

__all__ = [
    "hash_password",
    "verify_password",
    "issue_session_token",
    "verify_session_token",
    "issue_login_challenge",
    "verify_login_challenge_token",
    "hash_client_key",
    "extract_client_ip",
    "check_rate_limit",
    "record_rate_failure",
    "clear_rate_failures",
    "verify_razorpay_webhook_hmac",
]


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def issue_session_token(payload: dict[str, Any], secret: str, ttl_sec: int = SESSION_TTL_SEC) -> str:
    if not secret:
        raise RuntimeError("SESSION_SECRET is not configured.")
    now = int(time.time())
    body = dict(payload)
    body["iat"] = now
    body["exp"] = now + ttl_sec
    body["jti"] = secrets.token_hex(8)
    raw = _b64encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session_token(token: str, secret: str) -> dict[str, Any] | None:
    if not secret or not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig.strip()):
        return None
    try:
        payload = json.loads(_b64decode(raw).decode("utf-8"))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def extract_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def hash_client_key(raw: str) -> str:
    return hashlib.sha256(f"crewis:{raw}".encode("utf-8")).hexdigest()


def check_rate_limit(db: Session, client_key: str) -> None:
    key_hash = hash_client_key(client_key)
    row = db.get(LoginRateLimit, key_hash)
    if not row:
        return
    now = time.time()
    if row.locked_until > now:
        wait_s = max(1, int(row.locked_until - now))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Retry in {wait_s} seconds.",
        )


def record_rate_failure(db: Session, client_key: str) -> None:
    key_hash = hash_client_key(client_key)
    now = time.time()
    row = db.get(LoginRateLimit, key_hash)
    if row is None:
        row = LoginRateLimit(key_hash=key_hash, attempts=1, window_started_at=now, locked_until=0.0)
        db.add(row)
    else:
        if now - row.window_started_at > RATE_LIMIT_WINDOW_SEC:
            row.attempts = 1
            row.window_started_at = now
            row.locked_until = 0.0
        else:
            row.attempts += 1
        if row.attempts >= RATE_LIMIT_MAX_ATTEMPTS:
            row.locked_until = now + RATE_LIMIT_LOCK_SEC
    db.commit()


def clear_rate_failures(db: Session, client_key: str) -> None:
    key_hash = hash_client_key(client_key)
    row = db.get(LoginRateLimit, key_hash)
    if row is not None:
        db.delete(row)
        db.commit()


def verify_razorpay_webhook_hmac(raw_body: bytes, signature: str, secret: str) -> bool:
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def _challenge_signing_key(signing_secret: str) -> bytes:
    return hmac.new(signing_secret.encode("utf-8"), _CHALLENGE_DOMAIN, hashlib.sha256).digest()


def issue_login_challenge(signing_secret: str, ttl_seconds: int = CHALLENGE_TTL_SEC) -> dict[str, Any]:
    """Create a cryptographically signed single-use 4- or 5-digit challenge (Kaashverse c2 style)."""
    if not signing_secret:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super Admin login disabled until server auth secrets are configured.",
        )
    num_digits = 4 if secrets.randbelow(2) == 0 else 5
    low = 10 ** (num_digits - 1)
    code_num = secrets.randbelow(9 * low) + low
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_urlsafe(10)
    payload = f"c2.{exp}.{code_num}.{nonce}"
    sig = hmac.new(_challenge_signing_key(signing_secret), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "question": str(code_num),
        "challenge_token": f"{payload}.{sig}",
        "expires_in": ttl_seconds,
    }


def verify_login_challenge_token(
    challenge_token: str | None,
    signing_secret: str,
    db: Session,
    now: float | None = None,
) -> int:
    """Verify c2 signature, expiry, and DB-backed single-use nonce; return digit sum."""
    if not challenge_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing captcha challenge.")
    parts = challenge_token.strip().split(".")
    if len(parts) != 5 or parts[0] != "c2":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid captcha challenge.")
    version, exp_s, code_s, nonce, provided_sig = parts
    if not (len(code_s) in (4, 5) and code_s.isascii() and code_s.isdigit() and code_s[0] != "0"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid captcha challenge.")
    try:
        exp = int(exp_s)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid captcha challenge.")
    ts = now if now is not None else time.time()
    if exp < int(ts):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Captcha expired. Refresh and try again.")
    payload = f"{version}.{exp_s}.{code_s}.{nonce}"
    expected_sig = hmac.new(_challenge_signing_key(signing_secret), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid captcha challenge.")

    nonce_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    try:
        db.execute(delete(UsedChallenge).where(UsedChallenge.expires_at < float(ts)))
        db.add(UsedChallenge(nonce_hash=nonce_hash, expires_at=float(exp)))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Captcha already used. Refresh and try again.",
        )
    return sum(int(ch) for ch in code_s)
