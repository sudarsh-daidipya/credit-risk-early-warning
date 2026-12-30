"""CR-EWIS v2.0 FastAPI Control & Analytics API (Kaashverse architecture)."""
from __future__ import annotations

import hmac
import io
import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import pandas as pd
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.csv_analyzer import prepare_uploaded_portfolio
from app.pricing import GST_RATE_PCT, PAID_PLAN_ORDER, PLANS, SAC_CODE, calculate_gst_breakdown
from app.saas_control_plane import ADDITIONAL_USER_FEE_INR
from app.telegram_otp import normalize_phone
from services.api.app.byodb import (
    ENGINE_CATALOG,
    MAX_FILE_BYTES,
    check_plan_access,
    fetch_external_database,
    fetch_sqlite_upload,
)
from services.api.app.config import REPO_ROOT, Settings, get_settings
from services.api.app.database import Base, build_engine, get_db_dependency, make_session_factory
from services.api.app.models import (
    AlertDisposition,
    ErasureRequest,
    PaymentRequest,
    Tenant,
    TenantUser,
)
from services.api.app.portfolio import (
    extract_ews_alerts,
    load_synthetic_portfolio,
    summarize_portfolio,
)
from services.api.app.security import (
    check_rate_limit,
    clear_rate_failures,
    extract_client_ip,
    hash_password,
    issue_login_challenge,
    issue_session_token,
    record_rate_failure,
    verify_login_challenge_token,
    verify_password,
    verify_razorpay_webhook_hmac,
    verify_session_token,
)

MAX_CSV_UPLOAD_BYTES = 2 * 1024 * 1024
ALLOWED_DISPOSITIONS = ("OPEN", "UNDER_REVIEW", "ESCALATED", "RESOLVED", "FALSE_POSITIVE")


class SignupRequest(BaseModel):
    org_name: str = Field(min_length=2, max_length=160)
    admin_name: str = Field(min_length=2, max_length=120)
    admin_email: str = Field(min_length=5, max_length=160)
    admin_password: str = Field(min_length=8, max_length=128)
    phone: str = Field(default="", max_length=24)
    plan_code: Literal["TEST", "LITE", "PRO"] = "LITE"
    payment_ref: str = Field(default="PENDING_RAZORPAY", max_length=120)
    confirm_adult_21: bool = True


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=128)
    confirm_adult_21: bool = True


class DispositionUpsertRequest(BaseModel):
    alert_id: str = Field(min_length=3, max_length=80)
    new_status: Literal["OPEN", "UNDER_REVIEW", "ESCALATED", "RESOLVED", "FALSE_POSITIVE"]
    notes: str = Field(default="", max_length=1000)


class BrandingUpdateRequest(BaseModel):
    org_name: str = Field(min_length=2, max_length=160)
    desk_title: str = Field(min_length=2, max_length=200)


class InviteUserRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=160)
    temp_password: str = Field(min_length=8, max_length=128)
    role: Literal["Analyst", "Manager", "Auditor"] = "Analyst"


class UserStatusRequest(BaseModel):
    status: Literal["Active", "Suspended"]


class SeatRequestPayload(BaseModel):
    extra_seats: int = Field(ge=1, le=50)
    payment_ref: str = Field(min_length=4, max_length=120)


class ErasurePayload(BaseModel):
    subject_token: str = Field(min_length=3, max_length=120)
    reason: str = Field(default="", max_length=500)


class OwnerCaptchaLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=256)
    captcha_answer: str = Field(default="", max_length=64)
    challenge_token: str = Field(min_length=8, max_length=512)


class ByodbConnectRequest(BaseModel):
    engine: Literal["postgresql", "oracle", "mssql", "mongodb"]
    host: str = Field(default="", max_length=255)
    port: str = Field(default="", max_length=10)
    database: str = Field(min_length=1, max_length=120)
    username: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=256)
    query_mode: Literal["table", "sql"] = "table"
    table_name: str = Field(default="", max_length=160)
    custom_sql: str = Field(default="", max_length=4000)
    mongo_uri: str = Field(default="", max_length=512)
    mongo_filter_json: str = Field(default="", max_length=1000)
    stress_pct: float = Field(default=0.0, ge=-50.0, le=200.0)


def _norm_email(email: str) -> str:
    return email.strip().lower()


def _is_valid_email(email: str) -> bool:
    parts = email.split("@")
    return len(parts) == 2 and bool(parts[0]) and "." in parts[1] and " " not in email


def _is_reserved_owner(settings: Settings, email: str = "", phone: str = "") -> bool:
    own_email = settings.platform_owner_email.strip().lower()
    own_phone = ""
    if settings.platform_owner_phone.strip():
        try:
            own_phone = normalize_phone(settings.platform_owner_phone)
        except ValueError:
            own_phone = settings.platform_owner_phone.strip()
    if email and own_email and email.strip().lower() == own_email:
        return True
    if phone and own_phone:
        try:
            if normalize_phone(phone) == own_phone:
                return True
        except ValueError:
            pass
    return False


def _utc_str(dt: datetime | None = None) -> str:
    val = dt or datetime.now(timezone.utc)
    return val.strftime("%Y-%m-%d %H:%M:%S UTC")


def _session_dict_from_user(tenant: Tenant, user: TenantUser) -> dict[str, Any]:
    return {
        "tier": "PAID_TENANT" if tenant.status == "ACTIVE" else "PENDING_TENANT",
        "org_id": tenant.org_id,
        "org_name": tenant.org_name,
        "desk_title": tenant.desk_title,
        "workspace_status": tenant.status,
        "plan_code": tenant.plan_code,
        "plan_name": tenant.plan_name,
        "plan_expires_at": tenant.plan_expires_at,
        "user_id": user.user_id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "is_owner": False,
    }


def _activate_plan_record(db: Session, tenant: Tenant, plan_code: str, payment_ref: str, gateway: str, req_row: PaymentRequest | None = None) -> None:
    plan_key = plan_code.strip().upper()
    if plan_key not in PLANS:
        plan_key = "LITE"
    spec = PLANS[plan_key]
    bill = calculate_gst_breakdown(plan_key)
    tenant.status = "ACTIVE"
    tenant.plan_code = plan_key
    tenant.plan_name = spec.name
    tenant.purchased_seats = max(int(tenant.purchased_seats), spec.included_seats)
    tenant.plan_expires_at = _utc_str(datetime.now(timezone.utc) + timedelta(days=spec.duration_days))
    tenant.payment_ref = payment_ref
    tenant.total_billed_inr = round(float(tenant.total_billed_inr) + float(bill["total_inr"]), 2)
    if req_row is not None:
        req_row.status = "APPROVED"
        req_row.approved_at = datetime.now(timezone.utc)
    else:
        db.add(
            PaymentRequest(
                request_id=f"RZP_{secrets.token_hex(3).upper()}",
                org_id=tenant.org_id,
                org_name=tenant.org_name,
                admin_email=tenant.admin_email,
                request_type=f"PLAN_{plan_key}",
                plan_code=plan_key,
                gateway=gateway,
                seats_added=spec.included_seats,
                base_inr=bill["base_inr"],
                gst_inr=bill["gst_total_inr"],
                amount_inr=bill["total_inr"],
                payment_ref=payment_ref,
                status="APPROVED",
                approved_at=datetime.now(timezone.utc),
            )
        )


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    engine = build_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    get_db = get_db_dependency(session_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(bind=engine)
        yield
        engine.dispose()

    docs_url = None if settings.is_production() else "/docs"
    redoc_url = None if settings.is_production() else "/redoc"
    openapi_url = None if settings.is_production() else "/openapi.json"

    api = FastAPI(
        title=settings.app_name,
        version=settings.version,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    api.state.settings = settings
    api.state.engine = engine
    api.state.session_factory = session_factory

    api.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Razorpay-Signature"],
    )

    def _get_current_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
        token = authorization.split(" ", 1)[1].strip()
        payload = verify_session_token(token, settings.signing_secret())
        if not payload:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session token.")
        return payload

    def _require_admin(user: dict[str, Any] = Depends(_get_current_user)) -> dict[str, Any]:
        if user.get("role") not in ("Workspace Admin", "Platform Owner") and not user.get("is_owner"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace Admin role required.")
        return user

    def _require_owner(user: dict[str, Any] = Depends(_get_current_user)) -> dict[str, Any]:
        if not user.get("is_owner") and user.get("role") != "Platform Owner":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform Owner privileges required.")
        return user

    # ------------------------------------------------------------------
    # Liveness & Health (Kaashverse AT-05 pattern)
    # ------------------------------------------------------------------
    @api.api_route("/livez", methods=["GET", "HEAD"])
    def livez():
        return {"status": "alive", "service": "crewis-api", "version": settings.version}

    @api.get("/health")
    def health(db: Session = Depends(get_db)):
        t0 = datetime.now(timezone.utc)
        db.execute(text("SELECT 1"))
        latency_ms = round((datetime.now(timezone.utc) - t0).total_seconds() * 1000.0, 2)
        return {
            "status": "healthy",
            "service": "crewis-api",
            "version": settings.version,
            "env": settings.env,
            "db_latency_ms": latency_ms,
            "razorpay_configured": settings.razorpay_configured(),
            "telegram_configured": settings.telegram_configured(),
        }

    # ------------------------------------------------------------------
    # Public Showcase & Synthetic Analytics Endpoints
    # ------------------------------------------------------------------
    @api.get("/api/v1/public/overview")
    def public_overview():
        plans = []
        for code in PAID_PLAN_ORDER:
            spec = PLANS[code]
            bill = calculate_gst_breakdown(code)
            plans.append(
                {
                    "code": spec.code,
                    "name": spec.name,
                    "badge": spec.badge,
                    "tagline": spec.tagline,
                    "billing_cycle": spec.billing_cycle,
                    "duration_days": spec.duration_days,
                    "included_seats": spec.included_seats,
                    "max_loans_hint": spec.max_loans_hint,
                    "base_inr": bill["base_inr"],
                    "gst_rate_pct": bill["gst_rate_pct"],
                    "gst_inr": bill["gst_total_inr"],
                    "total_inr": bill["total_inr"],
                    "features": spec.features,
                }
            )
        eval_report = {}
        eval_path = REPO_ROOT / "deployment" / "model_eval_report.json"
        if eval_path.exists():
            try:
                raw_ev = json.loads(eval_path.read_text(encoding="utf-8"))
                eval_report = {
                    "model_version": raw_ev.get("model_version", ""),
                    "score_date": raw_ev.get("score_date", ""),
                    "dataset_type": raw_ev.get("dataset_type", "SYNTHETIC_ONLY"),
                    "eligible_scored_accounts": raw_ev.get("eligible_scored_accounts", 0),
                    "metrics": raw_ev.get("metrics", {}),
                }
            except Exception:
                eval_report = {}

        return {
            "product": "CR-EWIS v2.0",
            "alias": "analytics.sudarsh",
            "data_classification": "SYNTHETIC_ONLY",
            "disclaimer": "100% synthetic, non-identifiable data for decision-support analytics demonstration only.",
            "gst_rate_pct": GST_RATE_PCT,
            "sac_code": SAC_CODE,
            "additional_seat_fee_inr": ADDITIONAL_USER_FEE_INR,
            "plans": plans,
            "model_governance": eval_report,
        }

    @api.get("/api/v1/public/portfolio/summary")
    def public_portfolio_summary(stress_pct: float = Query(default=0.0, ge=-50.0, le=200.0)):
        df, source, as_of = load_synthetic_portfolio()
        return summarize_portfolio(df, as_of=as_of, source_label=source, stress_pct=stress_pct)

    @api.get("/api/v1/public/ews/alerts")
    def public_ews_alerts(
        severity: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=250),
    ):
        df, source, as_of = load_synthetic_portfolio()
        alerts = extract_ews_alerts(df, limit=limit)
        if severity and severity.upper() != "ALL":
            alerts = [a for a in alerts if a["severity"] == severity.upper()]
        return {"source": source, "as_of_date": as_of, "synthetic_only": True, "count": len(alerts), "alerts": alerts}

    @api.post("/api/v1/public/portfolio/analyze-csv")
    async def analyze_csv_in_ram(file: UploadFile = File(...), stress_pct: float = Query(default=0.0, ge=-50.0, le=200.0)):
        fname = (file.filename or "").lower()
        if not (fname.endswith(".csv") or fname.endswith(".xlsx")):
            raise HTTPException(status_code=400, detail="Only .csv and .xlsx files are accepted by the RAM analyzer endpoint.")
        content = await file.read()
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds 5 MB limit.")
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        try:
            raw_df = (
                pd.read_csv(io.BytesIO(content))
                if fname.endswith(".csv")
                else pd.read_excel(io.BytesIO(content))
            )
            scored = prepare_uploaded_portfolio(raw_df)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        src_label = "EXCEL_UPLOAD_RAM" if fname.endswith(".xlsx") else "CSV_UPLOAD_RAM"
        summary = summarize_portfolio(
            scored,
            as_of=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            source_label=src_label,
            stress_pct=stress_pct,
        )
        alerts = extract_ews_alerts(scored, limit=100)
        return {"summary": summary, "alerts": alerts, "zero_disk_persistence": True}

    @api.post("/api/v1/public/privacy/erasure")
    def submit_erasure_request(payload: ErasurePayload, request: Request, db: Session = Depends(get_db)):
        ip_key = f"erasure:{extract_client_ip(request)}"
        check_rate_limit(db, ip_key)
        record_rate_failure(db, ip_key)
        ticket_id = f"DEL_{secrets.token_hex(4).upper()}"
        db.add(
            ErasureRequest(
                ticket_id=ticket_id,
                org_id="PUBLIC_PORTAL",
                subject_token=payload.subject_token.strip(),
                reason=payload.reason.strip(),
                status="LOGGED",
                requested_by="portal-user",
            )
        )
        db.commit()
        return {"ticket_id": ticket_id, "status": "LOGGED", "sla": "7 business days"}

    # ------------------------------------------------------------------
    # Authentication & Tenant Onboarding
    # ------------------------------------------------------------------
    @api.post("/api/v1/auth/signup", status_code=status.HTTP_201_CREATED)
    def signup(payload: SignupRequest, request: Request, db: Session = Depends(get_db)):
        if not payload.confirm_adult_21:
            raise HTTPException(status_code=400, detail="Authorised adult operator (21+) confirmation is required.")
        email_clean = _norm_email(payload.admin_email)
        if not _is_valid_email(email_clean):
            raise HTTPException(status_code=400, detail="Enter a valid Admin email address.")

        phone_clean = ""
        if payload.phone.strip():
            try:
                phone_clean = normalize_phone(payload.phone)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        if _is_reserved_owner(settings, email=email_clean, phone=phone_clean):
            raise HTTPException(status_code=403, detail="This email or phone is reserved for the Platform Owner account.")

        existing = db.execute(select(TenantUser).where(TenantUser.email == email_clean)).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email is already registered.")
        if phone_clean:
            ex_ph = db.execute(select(TenantUser).where(TenantUser.phone == phone_clean)).scalar_one_or_none()
            if ex_ph:
                raise HTTPException(status_code=409, detail="This mobile number is already registered.")

        spec = PLANS[payload.plan_code]
        bill = calculate_gst_breakdown(payload.plan_code)
        org_id = f"ORG_{secrets.token_hex(4).upper()}"
        user_id = f"USR_{secrets.token_hex(3).upper()}"
        ref_clean = payload.payment_ref.strip() or "PENDING_RAZORPAY"

        tenant = Tenant(
            org_id=org_id,
            org_name=payload.org_name.strip(),
            desk_title=f"{payload.org_name.strip()} - Credit Risk & EWS Command Center",
            admin_name=payload.admin_name.strip(),
            admin_email=email_clean,
            admin_phone=phone_clean,
            status="PENDING_PAYMENT_VERIFICATION",
            plan_code=payload.plan_code,
            plan_name=spec.name,
            purchased_seats=spec.included_seats,
            base_amount_inr=bill["base_inr"],
            gst_amount_inr=bill["gst_total_inr"],
            payment_ref=ref_clean,
        )
        user = TenantUser(
            user_id=user_id,
            org_id=org_id,
            name=payload.admin_name.strip(),
            email=email_clean,
            phone=phone_clean,
            password_hash=hash_password(payload.admin_password),
            role="Workspace Admin",
            status="Active",
        )
        pay_req = PaymentRequest(
            request_id=f"PAY_{secrets.token_hex(3).upper()}",
            org_id=org_id,
            org_name=tenant.org_name,
            admin_email=email_clean,
            request_type=f"PLAN_{payload.plan_code}",
            plan_code=payload.plan_code,
            gateway="MANUAL",
            seats_added=spec.included_seats,
            base_inr=bill["base_inr"],
            gst_inr=bill["gst_total_inr"],
            amount_inr=bill["total_inr"],
            payment_ref=ref_clean,
            status="PENDING",
        )
        db.add(tenant)
        db.add(user)
        db.add(pay_req)
        db.commit()

        session_payload = _session_dict_from_user(tenant, user)
        secret = settings.signing_secret()
        token = issue_session_token(session_payload, secret) if secret else ""
        return {"user": session_payload, "access_token": token, "payment_request_id": pay_req.request_id}

    @api.post("/api/v1/auth/login")
    def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
        if not payload.confirm_adult_21:
            raise HTTPException(status_code=400, detail="Authorised adult operator (21+) confirmation is required.")
        ip_key = f"login:{extract_client_ip(request)}:{payload.identifier.strip().lower()}"
        check_rate_limit(db, ip_key)

        ident = payload.identifier.strip()
        email_clean = ident.lower()
        phone_clean = ""
        if "@" not in ident:
            try:
                phone_clean = normalize_phone(ident)
            except ValueError:
                record_rate_failure(db, ip_key)
                raise HTTPException(status_code=401, detail="Invalid credentials.")

        # 1. Platform Owner login from environment (zero hardcoded creds)
        if settings.owner_configured() and _is_reserved_owner(settings, email=email_clean if "@" in ident else "", phone=phone_clean):
            if hmac.compare_digest(payload.password, settings.platform_owner_password):
                secret = settings.signing_secret()
                if not secret:
                    raise HTTPException(status_code=503, detail="SESSION_SECRET is not configured in production.")
                clear_rate_failures(db, ip_key)
                owner_payload = {
                    "tier": "PAID_TENANT",
                    "org_id": "PLATFORM_OWNER",
                    "org_name": "CR-EWIS Platform Command",
                    "desk_title": "CR-EWIS Platform Owner Command Center",
                    "workspace_status": "ACTIVE",
                    "plan_code": "PRO",
                    "plan_name": "Platform Owner (Unlimited)",
                    "plan_expires_at": "LIFETIME",
                    "user_id": "OWNER_001",
                    "name": settings.platform_owner_name,
                    "email": settings.platform_owner_email,
                    "phone": settings.platform_owner_phone,
                    "role": "Platform Owner",
                    "is_owner": True,
                }
                return {"user": owner_payload, "access_token": issue_session_token(owner_payload, secret)}

        # 2. Tenant user lookup in Neon PG / SQLite
        user: TenantUser | None = None
        if "@" in ident:
            user = db.execute(select(TenantUser).where(TenantUser.email == email_clean)).scalar_one_or_none()
        elif phone_clean:
            user = db.execute(select(TenantUser).where(TenantUser.phone == phone_clean)).scalar_one_or_none()

        if not user or not verify_password(payload.password, user.password_hash):
            record_rate_failure(db, ip_key)
            raise HTTPException(status_code=401, detail="Invalid email/phone or password.")
        if user.status != "Active":
            raise HTTPException(status_code=403, detail="This user seat is Suspended by the Workspace Admin.")

        tenant = db.get(Tenant, user.org_id)
        if not tenant:
            raise HTTPException(status_code=404, detail="Workspace not found.")
        secret = settings.signing_secret()
        if not secret:
            raise HTTPException(status_code=503, detail="SESSION_SECRET is not configured in production.")
        clear_rate_failures(db, ip_key)
        session_payload = _session_dict_from_user(tenant, user)
        return {"user": session_payload, "access_token": issue_session_token(session_payload, secret)}

    @api.get("/api/v1/auth/me")
    def auth_me(user: dict[str, Any] = Depends(_get_current_user), db: Session = Depends(get_db)):
        if not user.get("is_owner"):
            tenant = db.get(Tenant, str(user.get("org_id", "")))
            if tenant:
                user = dict(user)
                user["workspace_status"] = tenant.status
                user["tier"] = "PAID_TENANT" if tenant.status == "ACTIVE" else "PENDING_TENANT"
                user["plan_code"] = tenant.plan_code
                user["plan_name"] = tenant.plan_name
                user["desk_title"] = tenant.desk_title
        return {"user": user}

    # ------------------------------------------------------------------
    # Authenticated Workspace EWS Dispositions (Persisted in Neon PG)
    # ------------------------------------------------------------------
    @api.get("/api/v1/workspace/ews/alerts")
    def workspace_ews_alerts(
        user: dict[str, Any] = Depends(_get_current_user),
        db: Session = Depends(get_db),
        limit: int = Query(default=100, ge=1, le=250),
    ):
        org_id = str(user["org_id"])
        rows = db.execute(select(AlertDisposition).where(AlertDisposition.org_id == org_id)).scalars().all()
        disp_map = {
            r.alert_id: {"new_status": r.new_status, "reviewer": r.reviewer, "notes": r.notes}
            for r in rows
        }
        df, source, as_of = load_synthetic_portfolio()
        alerts = extract_ews_alerts(df, disposition_map=disp_map, limit=limit)
        return {"org_id": org_id, "source": source, "as_of_date": as_of, "count": len(alerts), "alerts": alerts}

    @api.post("/api/v1/workspace/ews/dispositions")
    def save_ews_disposition(
        payload: DispositionUpsertRequest,
        user: dict[str, Any] = Depends(_get_current_user),
        db: Session = Depends(get_db),
    ):
        org_id = str(user["org_id"])
        existing = db.execute(
            select(AlertDisposition).where(
                AlertDisposition.org_id == org_id,
                AlertDisposition.alert_id == payload.alert_id.strip(),
            )
        ).scalar_one_or_none()
        old_status = existing.new_status if existing else "OPEN"
        if existing:
            existing.old_status = old_status
            existing.new_status = payload.new_status
            existing.reviewer = str(user.get("email", user.get("name", "reviewer")))
            existing.notes = payload.notes.strip()
            existing.updated_at = datetime.now(timezone.utc)
        else:
            existing = AlertDisposition(
                org_id=org_id,
                alert_id=payload.alert_id.strip(),
                old_status=old_status,
                new_status=payload.new_status,
                reviewer=str(user.get("email", user.get("name", "reviewer"))),
                notes=payload.notes.strip(),
            )
            db.add(existing)
        db.commit()
        return {
            "org_id": org_id,
            "alert_id": existing.alert_id,
            "old_status": old_status,
            "new_status": existing.new_status,
            "reviewer": existing.reviewer,
        }

    # ------------------------------------------------------------------
    # Bring Your Own Database (BYODB) — Active Workspaces / Owner Only
    # Zero disk/DB persistence of credentials or client rows.
    # ------------------------------------------------------------------
    def _resolve_active_plan(user: dict[str, Any], db: Session) -> tuple[str, bool]:
        if user.get("is_owner") or user.get("role") == "Platform Owner":
            return "PRO", True
        tenant = db.get(Tenant, str(user.get("org_id", "")))
        if not tenant or tenant.status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="An ACTIVE paid workspace is required to connect external databases.",
            )
        return str(tenant.plan_code).upper(), False

    @api.get("/api/v1/workspace/byodb/engines")
    def list_byodb_engines(user: dict[str, Any] = Depends(_get_current_user), db: Session = Depends(get_db)):
        is_owner = bool(user.get("is_owner") or user.get("role") == "Platform Owner")
        plan_code = "PRO"
        workspace_active = is_owner
        if not is_owner:
            tenant = db.get(Tenant, str(user.get("org_id", "")))
            if tenant:
                plan_code = str(tenant.plan_code).upper()
                workspace_active = tenant.status == "ACTIVE"
        engines = [
            {
                **eng,
                "unlocked": workspace_active and check_plan_access(plan_code, eng["id"], is_owner=is_owner),
            }
            for eng in ENGINE_CATALOG
        ]
        return {"plan_code": plan_code, "workspace_active": workspace_active, "engines": engines}

    @api.post("/api/v1/workspace/byodb/connect")
    def connect_byodb(
        payload: ByodbConnectRequest,
        user: dict[str, Any] = Depends(_get_current_user),
        db: Session = Depends(get_db),
    ):
        plan_code, is_owner = _resolve_active_plan(user, db)
        if not check_plan_access(plan_code, payload.engine, is_owner=is_owner):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Your current plan ({plan_code}) does not include the '{payload.engine}' connector. Upgrade to unlock.",
            )
        try:
            raw_df, conn_label = fetch_external_database(
                engine=payload.engine,
                host=payload.host,
                port=payload.port,
                database=payload.database,
                username=payload.username,
                password=payload.password,
                query_mode=payload.query_mode,
                table_name=payload.table_name,
                custom_sql=payload.custom_sql,
                mongo_filter_json=payload.mongo_filter_json,
                mongo_uri=payload.mongo_uri,
                is_production=settings.is_production(),
            )
            scored = prepare_uploaded_portfolio(raw_df)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Database connection/query failed: {exc}") from exc

        summary = summarize_portfolio(
            scored,
            as_of=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            source_label=conn_label,
            stress_pct=payload.stress_pct,
        )
        alerts = extract_ews_alerts(scored, limit=100)
        return {"summary": summary, "alerts": alerts, "zero_disk_persistence": True}

    @api.post("/api/v1/workspace/byodb/sqlite")
    async def connect_byodb_sqlite(
        file: UploadFile = File(...),
        query_mode: str = Form(default="table"),
        table_name: str = Form(default=""),
        custom_sql: str = Form(default=""),
        stress_pct: float = Form(default=0.0),
        user: dict[str, Any] = Depends(_get_current_user),
        db: Session = Depends(get_db),
    ):
        plan_code, is_owner = _resolve_active_plan(user, db)
        if not check_plan_access(plan_code, "sqlite", is_owner=is_owner):
            raise HTTPException(status_code=403, detail="SQLite connector requires an active paid plan.")
        fname = (file.filename or "").lower()
        if not (fname.endswith(".db") or fname.endswith(".sqlite") or fname.endswith(".sqlite3")):
            raise HTTPException(status_code=400, detail="Upload a .db, .sqlite, or .sqlite3 file.")
        raw_bytes = await file.read()
        try:
            raw_df, conn_label = fetch_sqlite_upload(
                raw_bytes,
                query_mode=query_mode if query_mode in ("table", "sql") else "table",
                table_name=table_name,
                custom_sql=custom_sql,
            )
            scored = prepare_uploaded_portfolio(raw_df)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"SQLite read failed: {exc}") from exc
        summary = summarize_portfolio(
            scored,
            as_of=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            source_label=conn_label,
            stress_pct=stress_pct,
        )
        alerts = extract_ews_alerts(scored, limit=100)
        return {"summary": summary, "alerts": alerts, "zero_disk_persistence": True}

    # ------------------------------------------------------------------
    # Admin & Seat Management (Fail-Closed RBAC)
    # ------------------------------------------------------------------
    @api.get("/api/v1/admin/workspace")
    def admin_workspace(admin: dict[str, Any] = Depends(_require_admin), db: Session = Depends(get_db)):
        if admin.get("is_owner"):
            return {"is_owner": True, "workspace": admin}
        tenant = db.get(Tenant, str(admin["org_id"]))
        if not tenant:
            raise HTTPException(status_code=404, detail="Workspace not found.")
        return {
            "is_owner": False,
            "workspace": {
                "org_id": tenant.org_id,
                "org_name": tenant.org_name,
                "desk_title": tenant.desk_title,
                "status": tenant.status,
                "plan_code": tenant.plan_code,
                "plan_name": tenant.plan_name,
                "plan_expires_at": tenant.plan_expires_at,
                "purchased_seats": tenant.purchased_seats,
                "used_seats": len(tenant.users),
                "total_billed_inr": float(tenant.total_billed_inr),
                "users": [
                    {
                        "user_id": u.user_id,
                        "name": u.name,
                        "email": u.email,
                        "role": u.role,
                        "status": u.status,
                    }
                    for u in tenant.users
                ],
            },
        }

    @api.put("/api/v1/admin/branding")
    def admin_branding(payload: BrandingUpdateRequest, admin: dict[str, Any] = Depends(_require_admin), db: Session = Depends(get_db)):
        if admin.get("is_owner"):
            raise HTTPException(status_code=400, detail="Select a tenant workspace to update branding.")
        tenant = db.get(Tenant, str(admin["org_id"]))
        if not tenant:
            raise HTTPException(status_code=404, detail="Workspace not found.")
        tenant.org_name = payload.org_name.strip()
        tenant.desk_title = payload.desk_title.strip()
        db.commit()
        return {"org_id": tenant.org_id, "org_name": tenant.org_name, "desk_title": tenant.desk_title}

    @api.post("/api/v1/admin/users", status_code=status.HTTP_201_CREATED)
    def invite_user(payload: InviteUserRequest, admin: dict[str, Any] = Depends(_require_admin), db: Session = Depends(get_db)):
        tenant = db.get(Tenant, str(admin["org_id"]))
        if not tenant:
            raise HTTPException(status_code=404, detail="Workspace not found.")
        if tenant.status != "ACTIVE":
            raise HTTPException(status_code=400, detail="Workspace must be ACTIVE before inviting team members.")
        if len(tenant.users) >= int(tenant.purchased_seats):
            raise HTTPException(
                status_code=400,
                detail=f"Seat quota reached ({len(tenant.users)}/{tenant.purchased_seats}). Request additional seats first.",
            )
        email_clean = _norm_email(payload.email)
        if not _is_valid_email(email_clean):
            raise HTTPException(status_code=400, detail="Enter a valid team member email.")
        if _is_reserved_owner(settings, email=email_clean):
            raise HTTPException(status_code=403, detail="Reserved Platform Owner email cannot be invited.")
        if db.execute(select(TenantUser).where(TenantUser.email == email_clean)).scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Email is already registered in a workspace.")

        usr = TenantUser(
            user_id=f"USR_{secrets.token_hex(3).upper()}",
            org_id=tenant.org_id,
            name=payload.name.strip(),
            email=email_clean,
            password_hash=hash_password(payload.temp_password),
            role=payload.role,
            status="Active",
        )
        db.add(usr)
        db.commit()
        return {"user_id": usr.user_id, "email": usr.email, "role": usr.role, "status": usr.status}

    @api.patch("/api/v1/admin/users/{user_id}/status")
    def toggle_user_status(
        user_id: str,
        payload: UserStatusRequest,
        admin: dict[str, Any] = Depends(_require_admin),
        db: Session = Depends(get_db),
    ):
        usr = db.execute(
            select(TenantUser).where(TenantUser.user_id == user_id, TenantUser.org_id == str(admin["org_id"]))
        ).scalar_one_or_none()
        if not usr:
            raise HTTPException(status_code=404, detail="User not found in workspace.")
        if usr.role == "Workspace Admin":
            raise HTTPException(status_code=400, detail="Primary Workspace Admin seat cannot be suspended.")
        usr.status = payload.status
        db.commit()
        return {"user_id": usr.user_id, "status": usr.status}

    @api.post("/api/v1/admin/seats/request", status_code=status.HTTP_201_CREATED)
    def request_seats(payload: SeatRequestPayload, admin: dict[str, Any] = Depends(_require_admin), db: Session = Depends(get_db)):
        tenant = db.get(Tenant, str(admin["org_id"]))
        if not tenant:
            raise HTTPException(status_code=404, detail="Workspace not found.")
        fee = float(payload.extra_seats * ADDITIONAL_USER_FEE_INR)
        req = PaymentRequest(
            request_id=f"PAY_{secrets.token_hex(3).upper()}",
            org_id=tenant.org_id,
            org_name=tenant.org_name,
            admin_email=tenant.admin_email,
            request_type="ADD_USER_SEATS",
            gateway="MANUAL",
            seats_added=payload.extra_seats,
            base_inr=fee,
            gst_inr=0.0,
            amount_inr=fee,
            payment_ref=payload.payment_ref.strip(),
            status="PENDING",
        )
        db.add(req)
        db.commit()
        return {"request_id": req.request_id, "amount_inr": fee, "status": req.status}

    # ------------------------------------------------------------------
    # Platform Owner Captcha Login (Kaashverse c2 + blank decoy trap)
    # ------------------------------------------------------------------
    @api.get("/api/v1/owner/auth/mode")
    def owner_auth_mode():
        if settings.dynamic_owner_auth_enabled():
            return {"mode": "dynamic-captcha", "enabled": True}
        if settings.owner_configured():
            return {"mode": "password-captcha", "enabled": True}
        return {"mode": "disabled", "enabled": False}

    @api.get("/api/v1/owner/auth/challenge")
    def owner_auth_challenge():
        if not settings.owner_configured():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super Admin login is not configured on the server yet.",
            )
        return issue_login_challenge(settings.signing_secret())

    @api.post("/api/v1/owner/auth/login")
    def owner_captcha_login(
        payload: OwnerCaptchaLoginRequest,
        request: Request,
        db: Session = Depends(get_db),
    ):
        if not settings.owner_configured():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super Admin login is not configured on the server yet.",
            )
        secret = settings.signing_secret()
        if not secret:
            raise HTTPException(status_code=503, detail="SESSION_SECRET is not configured in production.")

        ip_key = f"owner-login:{extract_client_ip(request)}"
        check_rate_limit(db, ip_key)

        # Decoy captcha trap: typing anything in the captcha answer input always rejects!
        if payload.captcha_answer.strip() != "":
            record_rate_failure(db, ip_key)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="you are a traitor")

        try:
            expected_sum = verify_login_challenge_token(payload.challenge_token, secret, db=db)
        except HTTPException:
            record_rate_failure(db, ip_key)
            raise

        ident = payload.username.strip()
        if settings.dynamic_owner_auth_enabled():
            expected_pass = f"{settings.owner_password_prefix}{expected_sum}{settings.owner_password_suffix}"
            user_ok = hmac.compare_digest(ident, settings.owner_username.strip())
            pass_ok = hmac.compare_digest(payload.password, expected_pass)
            auth_mode = "dynamic-captcha"
        else:
            phone_match = False
            if "@" not in ident and settings.platform_owner_phone.strip():
                try:
                    phone_match = normalize_phone(ident) == normalize_phone(settings.platform_owner_phone)
                except ValueError:
                    phone_match = False
            email_ok = bool(settings.platform_owner_email.strip()) and hmac.compare_digest(
                ident.lower(), settings.platform_owner_email.strip().lower()
            )
            user_ok = email_ok or phone_match
            pass_ok = hmac.compare_digest(payload.password, settings.platform_owner_password)
            auth_mode = "password-captcha"

        if not (user_ok and pass_ok):
            record_rate_failure(db, ip_key)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Super Admin credentials.")

        clear_rate_failures(db, ip_key)
        owner_payload = {
            "tier": "PAID_TENANT",
            "org_id": "PLATFORM_OWNER",
            "org_name": "CR-EWIS Platform Command",
            "desk_title": "CR-EWIS Platform Owner Command Center",
            "workspace_status": "ACTIVE",
            "plan_code": "PRO",
            "plan_name": "Platform Owner (Unlimited)",
            "plan_expires_at": "LIFETIME",
            "user_id": "OWNER_001",
            "name": settings.platform_owner_name,
            "email": settings.platform_owner_email or settings.owner_username,
            "phone": settings.platform_owner_phone,
            "role": "Platform Owner",
            "is_owner": True,
            "auth_mode": auth_mode,
        }
        return {"user": owner_payload, "access_token": issue_session_token(owner_payload, secret), "auth_mode": auth_mode}

    # ------------------------------------------------------------------
    # Platform Owner Queue & Payment Approval (Fail-Closed 403)
    # ------------------------------------------------------------------
    @api.get("/api/v1/owner/overview")
    def owner_overview(_owner: dict[str, Any] = Depends(_require_owner), db: Session = Depends(get_db)):
        tenants = db.execute(select(Tenant)).scalars().all()
        payments = db.execute(select(PaymentRequest).order_by(PaymentRequest.submitted_at.desc())).scalars().all()
        return {
            "tenants": [
                {
                    "org_id": t.org_id,
                    "org_name": t.org_name,
                    "admin_email": t.admin_email,
                    "status": t.status,
                    "plan_code": t.plan_code,
                    "seats": f"{len(t.users)}/{t.purchased_seats}",
                    "total_billed_inr": float(t.total_billed_inr),
                }
                for t in tenants
            ],
            "payments": [
                {
                    "request_id": p.request_id,
                    "org_id": p.org_id,
                    "org_name": p.org_name,
                    "request_type": p.request_type,
                    "plan_code": p.plan_code,
                    "seats_added": p.seats_added,
                    "amount_inr": float(p.amount_inr),
                    "payment_ref": p.payment_ref,
                    "status": p.status,
                }
                for p in payments
            ],
            "verified_revenue_inr": round(sum(float(p.amount_inr) for p in payments if p.status == "APPROVED"), 2),
        }

    @api.post("/api/v1/owner/payments/{request_id}/approve")
    def owner_approve_payment(request_id: str, _owner: dict[str, Any] = Depends(_require_owner), db: Session = Depends(get_db)):
        req = db.get(PaymentRequest, request_id)
        if not req:
            raise HTTPException(status_code=404, detail="Payment request not found.")
        if req.status == "APPROVED":
            return {"request_id": req.request_id, "status": "APPROVED", "idempotent_noop": True}
        tenant = db.get(Tenant, req.org_id)
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant workspace not found.")

        req_type = req.request_type.upper()
        if req_type == "NEW_WORKSPACE" or req_type.startswith("PLAN_"):
            plan_key = (req.plan_code or req_type.replace("PLAN_", "") or tenant.plan_code).upper()
            _activate_plan_record(db, tenant, plan_key, req.payment_ref, req.gateway, req_row=req)
        elif req_type == "ADD_USER_SEATS":
            tenant.purchased_seats = int(tenant.purchased_seats) + int(req.seats_added)
            tenant.additional_seats = int(tenant.additional_seats) + int(req.seats_added)
            tenant.total_billed_inr = round(float(tenant.total_billed_inr) + float(req.amount_inr), 2)
            req.status = "APPROVED"
            req.approved_at = datetime.now(timezone.utc)
        db.commit()
        return {"request_id": req.request_id, "status": "APPROVED", "org_status": tenant.status}

    # ------------------------------------------------------------------
    # Hardened Razorpay Webhook (HMAC-SHA256 fail-closed)
    # ------------------------------------------------------------------
    @api.post("/api/v1/webhooks/razorpay")
    async def razorpay_webhook(
        request: Request,
        x_razorpay_signature: str = Header(default=""),
        db: Session = Depends(get_db),
    ):
        raw_body = await request.body()
        if not settings.razorpay_webhook_secret.strip():
            raise HTTPException(status_code=503, detail="Razorpay webhook secret not configured.")
        if not verify_razorpay_webhook_hmac(raw_body, x_razorpay_signature, settings.razorpay_webhook_secret):
            raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")
        try:
            event = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc

        pay_entity = (((event.get("payload") or {}).get("payment") or {}).get("entity") or {})
        notes = pay_entity.get("notes") or {}
        payment_id = str(pay_entity.get("id", "")).strip()
        org_id = str(notes.get("org_id", "")).strip()
        plan_code = str(notes.get("plan_code", "")).strip().upper()

        if event.get("event") in ("payment.captured", "payment_link.paid") and payment_id and org_id and plan_code in PLANS:
            dup = db.execute(
                select(PaymentRequest).where(PaymentRequest.payment_ref == payment_id, PaymentRequest.status == "APPROVED")
            ).scalar_one_or_none()
            if dup:
                return JSONResponse({"ok": True, "idempotent_noop": True})
            tenant = db.get(Tenant, org_id)
            if tenant:
                _activate_plan_record(db, tenant, plan_code, payment_id, gateway="RAZORPAY_WEBHOOK")
                db.commit()
        return {"ok": True, "event": event.get("event", "ignored")}

    return api


app = create_app()
