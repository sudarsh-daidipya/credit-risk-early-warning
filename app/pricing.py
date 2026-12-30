"""
File: app/pricing.py
Project: CR-EWIS (Credit Risk, Loan Portfolio & Early Warning Intelligence System)
Purpose: Single source of truth for subscription plans (Test, Lite, Pro) and configurable Indian GST (SAC 998314).
"""

from dataclasses import dataclass
from typing import Dict, List

GST_RATE_PCT: float = 0.0  # Currently disabled (non-GST billing). Set to 18.0 once GSTIN is registered.
SAC_CODE: str = "998314"


@dataclass(frozen=True)
class PlanSpec:
    code: str
    name: str
    tagline: str
    base_price_inr: float
    billing_cycle: str
    duration_days: int
    included_seats: int
    max_loans_hint: str
    badge: str
    features: List[str]


PLANS: Dict[str, PlanSpec] = {
    "TEST": PlanSpec(
        code="TEST",
        name="Test Mode",
        tagline="Try full BYODB & PDF exports at minimal cost before subscribing",
        base_price_inr=50.0,
        billing_cycle="one-time (7 days)",
        duration_days=7,
        included_seats=1,
        max_loans_hint="Up to 5,000 loans",
        badge="TRIAL",
        features=[
            "7-day full access to Dedicated Workspace",
            "1 Workspace Admin seat",
            "CSV / Excel upload in volatile RAM",
            "EWS-001..008 Triage & 30-Day Forward PD",
            "PDF & HTML Executive Risk Memo exports",
            "Macro Stress-Testing Simulator",
        ],
    ),
    "LITE": PlanSpec(
        code="LITE",
        name="Lite Plan",
        tagline="Built for independent analysts, small NBFCs & lending teams",
        base_price_inr=500.0,
        billing_cycle="per month",
        duration_days=30,
        included_seats=3,
        max_loans_hint="Up to 25,000 loans",
        badge="POPULAR",
        features=[
            "Dedicated isolated tenant workspace (org_id)",
            "3 team seats (Admin + 2 Analyst/Manager/Auditor)",
            "CSV / Excel upload + PostgreSQL BYODB connector",
            "Full EWS-001..008 Workbench & Audit Trail",
            "30-Day Forward PD & Macro Stress Simulator",
            "PDF / HTML Executive Risk Memo & CSV exports",
        ],
    ),
    "PRO": PlanSpec(
        code="PRO",
        name="Pro Plan",
        tagline="Full multi-database enterprise risk desk for growing NBFCs & banks",
        base_price_inr=1499.0,
        billing_cycle="per month",
        duration_days=30,
        included_seats=11,
        max_loans_hint="Unlimited portfolio rows",
        badge="ENTERPRISE",
        features=[
            "Everything in Lite Plan",
            "11 team seats (1 Admin + 10 team members)",
            "All BYODB connectors: PostgreSQL, Oracle Thin & MS SQL Server",
            "Custom Organization & Command Center Branding",
            "Telegram OTP login & RBAC governance controls",
            "Priority support & full compliance audit exports",
        ],
    ),
}

PAID_PLAN_ORDER: List[str] = ["TEST", "LITE", "PRO"]


def calculate_gst_breakdown(plan_code: str, gst_rate_pct: float = GST_RATE_PCT) -> Dict[str, float]:
    """Calculates exact base, CGST/SGST (or IGST), total INR, and Razorpay amount in paise."""
    code = str(plan_code).strip().upper()
    if code not in PLANS:
        raise ValueError(f"Unknown plan code: {plan_code}")
    base = round(float(PLANS[code].base_price_inr), 2)
    gst_total = round(base * (gst_rate_pct / 100.0), 2)
    half_gst = round(gst_total / 2.0, 2)
    total_inr = round(base + gst_total, 2)
    amount_paise = int(round(total_inr * 100))
    return {
        "plan_code": code,
        "base_inr": base,
        "gst_rate_pct": float(gst_rate_pct),
        "cgst_inr": half_gst,
        "sgst_inr": round(gst_total - half_gst, 2),
        "gst_total_inr": gst_total,
        "total_inr": total_inr,
        "amount_paise": amount_paise,
    }


def format_inr_exact(amount: float) -> str:
    """Formats INR cleanly without trailing .00 for whole rupees."""
    if abs(amount - round(amount)) < 1e-6:
        return f"₹{int(round(amount)):,}"
    return f"₹{amount:,.2f}"
