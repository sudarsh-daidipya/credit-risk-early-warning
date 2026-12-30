"""Runtime configuration for CR-EWIS v2.0 FastAPI (zero hardcoded secrets)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

API_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = API_ROOT.parent.parent
SYNTHETIC_DATA_DIR = REPO_ROOT / "data" / "synthetic"
DEFAULT_SQLITE_PATH = API_ROOT / "data" / "crewis_api_dev.db"
DEFAULT_CORS_ORIGINS = (
    "https://analytics.sudarsh.test",
    "https://crewis-analytics.pages.dev",
    "https://kaashverse-portal.pages.dev",
    "http://127.0.0.1:8001",
    "http://localhost:8001",
    "http://127.0.0.1:5500",
    "http://localhost:5500",
)


def parse_cors_origins(raw: str | None) -> list[str]:
    """Parse comma-separated origins; fail closed and reject wildcard '*'."""
    if raw is None or not raw.strip():
        return list(DEFAULT_CORS_ORIGINS)
    allowed: list[str] = []
    for entry in raw.split(","):
        origin = entry.strip().rstrip("/")
        if not origin or "*" in origin:
            continue
        if origin.startswith("https://") or origin.startswith("http://"):
            if origin not in allowed:
                allowed.append(origin)
    return allowed


@dataclass(frozen=True)
class Settings:
    app_name: str = "CR-EWIS Analytics & SaaS API"
    version: str = "2.0.0"
    env: str = "local"
    database_url: str = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    session_secret: str = ""
    cors_origins_raw: str = ""
    platform_owner_email: str = ""
    platform_owner_phone: str = ""
    platform_owner_password: str = ""
    platform_owner_name: str = "Platform Owner"
    owner_username: str = ""
    owner_password_prefix: str = ""
    owner_password_suffix: str = ""
    razorpay_mode: str = "test"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""

    def is_production(self) -> bool:
        return self.env.strip().lower() == "production"

    def signing_secret(self) -> str:
        if self.session_secret.strip():
            return self.session_secret.strip()
        if self.is_production():
            return ""
        # Local dev deterministic fallback only when CREWIS_ENV != production
        return "local-dev-only-crewis-ephemeral-signing-key-do-not-use-in-prod"

    def cors_origins(self) -> list[str]:
        return parse_cors_origins(self.cors_origins_raw or None)

    def dynamic_owner_auth_enabled(self) -> bool:
        return bool(
            self.owner_username.strip()
            and self.owner_password_prefix.strip()
            and self.owner_password_suffix.strip()
        )

    def owner_configured(self) -> bool:
        return self.dynamic_owner_auth_enabled() or bool(
            (self.platform_owner_email.strip() or self.platform_owner_phone.strip())
            and self.platform_owner_password.strip()
        )

    def razorpay_configured(self) -> bool:
        kid = self.razorpay_key_id.strip()
        ksec = self.razorpay_key_secret.strip()
        if not kid or not ksec:
            return False
        if self.razorpay_mode.strip().lower() != "live" and not kid.startswith("rzp_test_"):
            return False
        return True

    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip())


def get_settings() -> Settings:
    return Settings(
        env=os.getenv("CREWIS_ENV", "local"),
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"),
        session_secret=os.getenv("SESSION_SECRET", ""),
        cors_origins_raw=os.getenv("CORS_ORIGINS", ""),
        platform_owner_email=os.getenv("PLATFORM_OWNER_EMAIL", ""),
        platform_owner_phone=os.getenv("PLATFORM_OWNER_PHONE", ""),
        platform_owner_password=os.getenv("PLATFORM_OWNER_PASSWORD", ""),
        platform_owner_name=os.getenv("PLATFORM_OWNER_NAME", "Platform Owner"),
        owner_username=os.getenv("OWNER_USERNAME", ""),
        owner_password_prefix=os.getenv("OWNER_PASSWORD_PREFIX", ""),
        owner_password_suffix=os.getenv("OWNER_PASSWORD_SUFFIX", ""),
        razorpay_mode=os.getenv("RAZORPAY_MODE", "test"),
        razorpay_key_id=os.getenv("RAZORPAY_KEY_ID", ""),
        razorpay_key_secret=os.getenv("RAZORPAY_KEY_SECRET", ""),
        razorpay_webhook_secret=os.getenv("RAZORPAY_WEBHOOK_SECRET", ""),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_bot_username=os.getenv("TELEGRAM_BOT_USERNAME", ""),
    )
