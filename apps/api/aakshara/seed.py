"""Synthetic demo seed: Manima platform users, plans, School A, School B, College C.

All data is fictional. Runs as the owner role. Refuses to run in production.
Usage: python -m aakshara.seed [--reset]
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_owner_engine
from .models_all import Base  # noqa: F401
from .modules.entitlements.models import (
    FeatureDefinition,
    FeatureDependency,
    Plan,
    PlanFeature,
    PlanVersion,
    ProviderReadiness,
    Subscription,
)
from .modules.identity.models import User
from .modules.tenancy.models import Campus, Membership, Tenant
from .registry.features import FEATURES
from .security.passwords import hash_password

DEMO_PASSWORD = "Demo@Aakshara2026"  # noqa: S105 - synthetic demo only; seeding refuses production
# Fixed TOTP secrets for demo privileged accounts so reviewers can generate codes (synthetic only).
DEMO_TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

CORE = [f.key for f in FEATURES if f.core]
SCHOOL_A = CORE + ["student.master", "academics.structure", "guardian.access", "admissions.crm", "admissions.public",
                   "admissions.seats", "admissions.entrance", "academics.attendance", "academics.timetable",
                   "academics.rollover", "academics.leave", "academics.diary", "academics.ptm", "academics.exams",
                   "finance.ledger", "finance.fees", "finance.offline", "finance.pay", "finance.qr", "finance.flex",
                   "finance.refund", "finance.reconcile", "finance.accounts", "finance.collect",
                   "documents.receipts", "documents.studio", "documents.print", "documents.verify", "documents.bulk",
                   "documents.whitelabel", "documents.whatsapp", "connect.whatsapp", "connect.email",
                   "campus.transport", "lms.core", "lms.content", "lms.assignments", "lms.quiz", "lms.grade_sync",
                   "studio.forms", "studio.fields", "studio.workflow", "studio.automation", "studio.reports",
                   "studio.dashboard", "studio.website", "migration.core", "migration.delta", "connect.helpdesk",
                   "academics.lesson_plan", "campus.postal", "connect.kb", "campus.labs", "connect.birthdays", "campus.cctv",
                   "student.discipline"]
SCHOOL_B = CORE + ["student.master", "academics.structure", "guardian.access", "academics.attendance",
                   "finance.ledger", "finance.fees", "finance.offline", "finance.pay", "finance.refund",
                   "documents.receipts", "documents.print", "documents.verify", "studio.workflow", "studio.reports",
                   "migration.core"]
COLLEGE_C = CORE + ["student.master", "academics.structure", "guardian.access", "admissions.crm", "admissions.public",
                    "admissions.seats", "academics.attendance", "academics.timetable", "academics.rollover",
                    "academics.exams", "exams.vault", "exams.revaluation", "academics.credits", "academics.obe",
                    "academics.affiliation", "lms.core", "lms.content", "lms.assignments", "lms.quiz", "lms.grade_sync",
                    "finance.ledger", "finance.fees", "finance.offline", "finance.pay", "finance.refund",
                    "finance.reconcile", "finance.accounts", "documents.receipts", "documents.studio",
                    "documents.print", "documents.verify", "documents.whitelabel", "campus.hostel", "campus.mess",
                    "campus.library", "career.placements", "career.internships", "career.alumni", "career.research",
                    "career.accreditation", "people.hr", "people.payroll", "studio.forms", "studio.workflow",
                    "studio.reports", "studio.dashboard", "migration.core", "connect.email",
                    "academics.lesson_plan", "connect.kb", "campus.labs", "exams.digital_evaluation",
                    "connect.birthdays"]
ALL_OPTIONAL = [f.key for f in FEATURES]

PLATFORM_USERS = [
    ("owner@manima.example", "Manima Platform Owner", ["platform_owner"]),
    ("operator@manima.example", "Manima Operator", ["platform_operator"]),
    ("approver@manima.example", "Manima Second Approver", ["platform_owner"]),
    ("billing@manima.example", "Manima Billing", ["platform_billing"]),
    ("support@manima.example", "Manima Support", ["platform_support"]),
    ("auditor@manima.example", "Manima Auditor", ["platform_auditor"]),
]

TENANTS = [
    ("school-a", "Sri Vidya School A (Demo)", "school", "pathashala-growth", [("MAIN", "Main Campus"), ("NORTH", "North Campus")]),
    ("school-b", "Green Valley School B (Demo)", "school", "pathashala-starter", [("MAIN", "Main Campus")]),
    ("college-c", "Godavari College C (Demo)", "college", "kalashala-pro", [("MAIN", "Main Campus")]),
]
TENANT_USERS = {
    # role -> (local part, name)
    "institution_owner": ("owner", "Institution Owner"),
    "principal": ("principal", "Principal"),
    "accountant": ("accounts", "Accountant"),
    "cashier": ("cashier", "Cashier"),
    "faculty": ("teacher", "Faculty Member"),
    "exam_controller": ("exams", "Exam Controller"),
    "admission_counsellor": ("admissions", "Admission Counsellor"),
    "transport_manager": ("transport", "Transport Manager"),
    "hr": ("hr", "HR Manager"),
    "payroll": ("payroll", "Payroll Officer"),
    "librarian": ("library", "Librarian"),
    "hostel_warden": ("hostel", "Hostel Warden"),
    "placement_officer": ("placements", "Placement Officer"),
    "store_manager": ("store", "Store Manager"),
    "gate_security": ("gate", "Gate Security"),
    "clinic": ("clinic", "Clinic Nurse"),
    "auditor": ("auditor", "Internal Auditor"),
    "migration_admin": ("migration", "Migration Admin"),
    "studio_admin": ("studio", "Studio Admin"),
    "hod": ("hod", "Head of Department"),
    "lms_coordinator": ("lms", "LMS Coordinator"),
    "driver": ("driver", "Bus Driver"),
}


def sync_registry(db: Session) -> None:
    existing = {f.key for f in db.scalars(select(FeatureDefinition))}
    for f in FEATURES:
        if f.key in existing:
            fd = db.get(FeatureDefinition, f.key)
        else:
            fd = FeatureDefinition(key=f.key)
            db.add(fd)
        fd.name, fd.domain, fd.edition, fd.core = f.name, f.domain, f.edition, f.core
        fd.quota_unit, fd.provider, fd.history_protected = f.quota_unit, f.provider, f.history_protected
    db.flush()
    db.execute(delete(FeatureDependency))
    for f in FEATURES:
        for d in f.depends:
            db.add(FeatureDependency(feature_key=f.key, depends_on=d))
    db.flush()


def ensure_plan(db: Session, code: str, name: str, edition: str, features: list[str], price_minor: int,
                unit: str = "per_student", quotas: dict | None = None) -> PlanVersion:
    plan = db.scalar(select(Plan).where(Plan.code == code))
    if plan is None:
        plan = Plan(code=code, name=name, edition=edition)
        db.add(plan)
        db.flush()
    pv = db.scalar(select(PlanVersion).where(PlanVersion.plan_id == plan.id, PlanVersion.version_no == 1))
    if pv is None:
        pv = PlanVersion(plan_id=plan.id, version_no=1, price_minor=price_minor, billing_unit=unit, period="annual")
        db.add(pv)
        db.flush()
        for k in sorted(set(features)):
            db.add(PlanFeature(plan_version_id=pv.id, feature_key=k, quota=(quotas or {}).get(k)))
    return pv


def ensure_user(db: Session, email: str, name: str, platform_roles: list[str] | None = None,
                mfa: bool = False) -> User:
    u = db.scalar(select(User).where(User.email == email))
    if u is None:
        u = User(email=email, full_name=name, password_hash=hash_password(DEMO_PASSWORD), status="active",
                 platform_roles=platform_roles or [], mfa_secret=DEMO_TOTP if mfa else None, mfa_enabled=mfa)
        db.add(u)
        db.flush()
    return u


def seed(db: Session) -> dict:
    sync_registry(db)
    # Prices are illustrative configuration values for synthetic plans, not Manima commercial pricing.
    plans = {
        "pathashala-starter": ensure_plan(db, "pathashala-starter", "Pathashala Starter (demo)", "school", SCHOOL_B, 5000,
                                          quotas={"student.master": 500}),
        "pathashala-growth": ensure_plan(db, "pathashala-growth", "Pathashala Growth (demo)", "school", SCHOOL_A, 9000,
                                         quotas={"student.master": 2000, "lms.core": 200}),
        "kalashala-pro": ensure_plan(db, "kalashala-pro", "Kalashala Pro (demo)", "college", COLLEGE_C, 12000,
                                     quotas={"student.master": 5000}),
        "enterprise-all": ensure_plan(db, "enterprise-all", "Enterprise (all modules, demo)", "both", ALL_OPTIONAL, 20000),
    }
    for email, name, roles in PLATFORM_USERS:
        ensure_user(db, email, name, roles, mfa=True)
    out = {}
    now = datetime.now(UTC)
    for slug, name, edition, plan_code, campuses in TENANTS:
        t = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if t is None:
            t = Tenant(slug=slug, name=name, edition=edition, lifecycle="active", is_demo=True,
                       branding={"institution_name": name, "primary_color": "#2154D8" if slug != "college-c" else "#1F5E3B",
                                 "accent_color": "#FFD45A"})
            db.add(t)
            db.flush()
            db.add(Subscription(tenant_id=t.id, plan_version_id=plans[plan_code].id, status="active",
                                current_period_start=now - timedelta(days=30), current_period_end=now + timedelta(days=335),
                                quantity=300))
            for prov in ("payments", "email", "sms", "whatsapp", "gps", "kokila", "meetings", "mandates", "lender", "ocr"):
                db.add(ProviderReadiness(tenant_id=t.id, provider=prov, adapter="sandbox", state="sandbox",
                                         account_ref=f"sandbox-{slug}" if prov == "payments" else None,
                                         notes="Labelled sandbox simulator; no live calls"))
            for code, cname in campuses:
                db.add(Campus(tenant_id=t.id, code=code, name=f"{cname}"))
            db.flush()
        # demo staff for every role; roles added in later releases reach existing demo tenants too
        for role, (local, label) in TENANT_USERS.items():
            u = ensure_user(db, f"{local}@{slug}.example", f"{label} ({slug})", mfa=True)
            if not db.scalar(select(Membership.id).where(Membership.tenant_id == t.id, Membership.user_id == u.id)):
                db.add(Membership(tenant_id=t.id, user_id=u.id, roles=[role]))
        out[slug] = t.id
    db.flush()
    return out


def main() -> None:
    s = get_settings()
    if s.env == "production":
        sys.exit("Refusing to seed synthetic data in production")
    from .seed_domain import seed_domain  # domain seed (students, fees, LMS...) added per checkpoint

    with Session(get_owner_engine()) as db:
        with db.begin():
            ids = seed(db)
        with db.begin():
            seed_domain(db, ids)
    print("Seeded tenants:", ", ".join(ids))


if __name__ == "__main__":
    main()
