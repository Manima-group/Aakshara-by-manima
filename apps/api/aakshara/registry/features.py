"""Stable feature registry (V4-31, V4-32, V3 p24-27).

Keys are immutable. Each separately sellable sub-feature has its own key. The registry is synced into
feature_definition / feature_dependency by migration+seed and validated as a DAG at import time.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Feature:
    key: str
    name: str
    domain: str
    edition: str = "both"  # both | school | college
    core: bool = False  # mandatory protected capability; cannot be disabled
    depends: tuple[str, ...] = ()
    quota_unit: str | None = None
    provider: str | None = None  # provider readiness required for live actions
    history_protected: bool = False  # disabled state keeps authorised history/obligations
    description: str = ""
    conflicts: tuple[str, ...] = field(default_factory=tuple)


F = Feature
FEATURES: list[Feature] = [
    # Core (always protected)
    F("core.identity", "Identity and sign-in", "core", core=True),
    F("core.tenancy", "Institution and campus hierarchy", "core", core=True),
    F("core.rbac", "Roles and permissions", "core", core=True),
    F("core.audit", "Audit history", "core", core=True),
    F("core.export", "Controlled data export", "core", core=True),
    F("saas.subscription", "Subscription administration", "core", core=True),
    # Foundations
    F("student.master", "Student records", "students", depends=("core.identity",), quota_unit="active_students"),
    F("academics.structure", "Academic structure", "academics", depends=("core.tenancy",)),
    F("guardian.access", "Guardian portal access", "students", depends=("student.master",)),
    # Admissions
    F("admissions.crm", "Admissions CRM", "admissions", depends=("student.master", "academics.structure")),
    F("admissions.public", "Public online application", "admissions", depends=("admissions.crm",)),
    F("admissions.entrance", "Entrance tests and interviews", "admissions", depends=("admissions.crm",)),
    F("admissions.seats", "Seat matrix and reservations", "admissions", depends=("admissions.crm",)),
    # Academics
    F("academics.attendance", "Attendance", "academics", depends=("student.master", "academics.structure")),
    F("academics.timetable", "Timetable engine", "academics", depends=("student.master", "academics.structure")),
    F("academics.rollover", "Academic year rollover", "academics", depends=("student.master", "academics.structure")),
    F("academics.leave", "Student leave", "academics", depends=("academics.attendance",)),
    F("academics.diary", "Digital diary and homework", "academics", depends=("student.master", "academics.structure")),
    F("academics.ptm", "Parent-teacher meetings", "academics", depends=("student.master", "academics.structure")),
    F("academics.lesson_plan", "Lesson planner", "academics", depends=("academics.structure",)),
    F("academics.exams", "Examinations", "exams", depends=("academics.structure",), history_protected=True),
    F("exams.vault", "Confidential question vault", "exams", depends=("academics.exams",)),
    F("exams.revaluation", "Revaluation", "exams", depends=("academics.exams",)),
    F("exams.online", "Online examinations", "exams", depends=("academics.exams",)),
    F("exams.digital_evaluation", "On-screen evaluation of scanned answer scripts", "exams", depends=("academics.exams",)),
    F("academics.credits", "Credits, SGPA/CGPA", "academics", edition="college", depends=("academics.structure",)),
    F("academics.obe", "Outcome-based education", "academics", edition="college", depends=("academics.structure",)),
    F("academics.affiliation", "University affiliation", "academics", edition="college", depends=("academics.structure",)),
    # LMS
    F("lms.core", "Aakshara Learn", "lms", depends=("student.master", "academics.structure"), quota_unit="courses"),
    F("lms.content", "LMS content library", "lms", depends=("lms.core",), quota_unit="storage_mb"),
    F("lms.assignments", "LMS assignments", "lms", depends=("lms.core",)),
    F("lms.quiz", "LMS quizzes", "lms", depends=("lms.core",)),
    F("lms.grade_sync", "LMS grade sync", "lms", depends=("lms.core", "academics.exams")),
    F("lms.live", "Live classes", "lms", depends=("lms.core",), provider="meetings"),
    F("lms.offline", "Offline LMS content", "lms", depends=("lms.core",)),
    F("lms.ai_tutor", "AI tutor", "lms", depends=("lms.core", "ai.kokila")),
    F("lms.peer", "Peer assessment", "lms", depends=("lms.assignments",)),
    F("lms.interop", "SCORM/xAPI/LTI", "lms", depends=("lms.core",), provider="lti"),
    F("lms.gamification", "Gamification", "lms", depends=("lms.core",)),
    F("lms.virtual_lab", "Virtual labs", "lms", depends=("lms.core",), provider="virtual_lab"),
    # Finance
    F("finance.ledger", "Finance ledger", "finance", depends=("core.tenancy",), history_protected=True),
    F("finance.fees", "Fee configuration and invoicing", "finance", depends=("finance.ledger", "student.master"), history_protected=True),
    F("finance.offline", "Counter collections (cash/cheque/transfer)", "finance", depends=("finance.fees",), history_protected=True),
    F("finance.pay", "Aakshara Pay online checkout", "finance", depends=("finance.fees",), provider="payments", history_protected=True),
    F("finance.qr", "Aakshara QR", "finance", depends=("finance.pay",), provider="payments", history_protected=True),
    F("finance.flex", "Aakshara Flex instalments", "finance", depends=("finance.fees",), history_protected=True),
    F("finance.autopay", "UPI AutoPay / eNACH mandates", "finance", depends=("finance.flex",), provider="mandates", history_protected=True),
    F("finance.credit", "Aakshara Credit (partner lender)", "finance", depends=("finance.fees",), provider="lender", history_protected=True),
    F("finance.collect", "Aakshara Collect reminders", "finance", depends=("finance.fees",)),
    F("finance.accounts", "Aakshara Accounts", "finance", depends=("finance.ledger",), history_protected=True),
    F("finance.reconcile", "Aakshara Reconcile", "finance", depends=("finance.ledger",), history_protected=True),
    F("finance.refund", "Refunds", "finance", depends=("finance.ledger",), history_protected=True),
    F("finance.budget", "Budgets and procurement approvals", "finance", depends=("finance.accounts",)),
    # Documents
    F("documents.receipts", "Fee receipts", "documents", depends=("finance.ledger",), history_protected=True),
    F("documents.studio", "Document Studio designer", "documents", depends=("documents.receipts",)),
    F("documents.print", "Print layouts", "documents", depends=("documents.receipts",)),
    F("documents.thermal", "Thermal printing", "documents", depends=("documents.print",), provider="thermal_printer"),
    F("documents.bulk", "Bulk document jobs", "documents", depends=("documents.receipts",)),
    F("documents.whatsapp", "WhatsApp receipt delivery", "documents", depends=("documents.receipts", "connect.whatsapp")),
    F("documents.verify", "QR verification", "documents", depends=("documents.receipts",)),
    F("documents.whitelabel", "White-label documents", "documents", depends=("documents.studio",)),
    # People
    F("people.hr", "Aakshara People HR", "people", depends=("core.tenancy",), quota_unit="staff"),
    F("people.recruit", "Recruitment", "people", depends=("people.hr",)),
    F("people.attendance", "Staff attendance", "people", depends=("people.hr",)),
    F("people.payroll", "Payroll", "people", depends=("people.hr",), history_protected=True),
    F("people.self_service", "Employee self-service", "people", depends=("people.hr",)),
    # Campus
    F("campus.transport", "Transport", "campus", depends=("student.master",)),
    F("campus.gps", "GPS tracking", "campus", depends=("campus.transport",), provider="gps"),
    F("campus.gate", "Gate and pickup", "campus", depends=("student.master",)),
    F("campus.visitors", "Visitor management", "campus", depends=("campus.gate",)),
    F("campus.hostel", "Hostel", "campus", depends=("student.master",)),
    F("campus.mess", "Mess", "campus", depends=("campus.hostel",)),
    F("campus.library", "Library", "campus", depends=("student.master",)),
    F("campus.digital_library", "Digital library", "campus", depends=("campus.library",), provider="content_license"),
    F("campus.canteen", "Canteen", "campus", depends=("core.tenancy",)),
    F("campus.pos", "Point of sale", "campus", depends=("campus.canteen", "finance.ledger")),
    F("campus.stores", "Uniform and stationery store", "campus", depends=("campus.inventory",)),
    F("campus.inventory", "Inventory and assets", "campus", depends=("core.tenancy",)),
    F("campus.procurement", "Procurement", "campus", depends=("campus.inventory", "finance.ledger")),
    F("campus.facilities", "Facility booking", "campus", depends=("core.tenancy",)),
    F("campus.maintenance", "Maintenance tickets", "campus", depends=("core.tenancy",)),
    F("campus.sports", "Sports, houses and clubs", "campus", depends=("student.master",)),
    F("campus.events", "Events", "campus", depends=("core.tenancy",)),
    F("campus.lost_found", "Lost and found", "campus", depends=("core.tenancy",)),
    F("campus.postal", "Post and courier register", "campus", depends=("core.tenancy",)),
    F("campus.labs", "Science and computer labs", "campus", depends=("core.tenancy",)),
    F("campus.cctv", "CCTV camera register and footage requests", "campus", depends=("core.tenancy",)),
    F("student.health", "Clinic and health records", "students", depends=("student.master",)),
    F("student.counselling", "Counselling", "students", depends=("student.master",)),
    F("student.discipline", "Discipline incidents (restricted)", "students", depends=("student.master",)),
    F("student.support", "Student support services", "students", depends=("student.master",)),
    F("student.portfolio", "Portfolio and achievements", "students", depends=("student.master",)),
    # Career (college; alumni optional both)
    F("career.placements", "Placements", "career", edition="college", depends=("student.master",)),
    F("career.internships", "Internships", "career", edition="college", depends=("student.master",)),
    F("career.alumni", "Alumni", "career", depends=("student.master",)),
    F("career.research", "Research projects", "career", edition="college", depends=("core.tenancy",)),
    F("career.accreditation", "Accreditation evidence (IQAC/NAAC/NBA)", "career", edition="college", depends=("academics.obe",)),
    # Studios
    F("studio.forms", "Form Studio", "studios", depends=("core.tenancy",)),
    F("studio.fields", "Custom Fields Studio", "studios", depends=("core.tenancy",)),
    F("studio.workflow", "Workflow Studio", "studios", depends=("core.rbac",)),
    F("studio.automation", "Automation Studio", "studios", depends=("studio.workflow",)),
    F("studio.reports", "Report Studio", "studios", depends=("core.export",)),
    F("studio.dashboard", "Dashboard Studio", "studios", depends=("studio.reports",)),
    F("studio.website", "Website Studio", "studios", depends=("core.tenancy",)),
    # Connect
    F("connect.email", "Email", "connect", provider="email", quota_unit="messages"),
    F("connect.sms", "SMS", "connect", provider="sms", quota_unit="messages"),
    F("connect.whatsapp", "WhatsApp Business", "connect", provider="whatsapp", quota_unit="messages"),
    F("connect.push", "Push notifications", "connect", provider="push"),
    F("connect.helpdesk", "Helpdesk and tickets", "connect", depends=("core.tenancy",)),
    F("connect.kb", "Knowledge base", "connect", depends=("core.tenancy",)),
    F("connect.birthdays", "Birthday wishes", "connect", depends=("student.master",)),
    # AI
    F("ai.kokila", "Kokila AI", "ai", provider="kokila", quota_unit="ai_units"),
    F("ai.admissions", "Kokila admissions agent", "ai", depends=("ai.kokila", "admissions.crm")),
    F("ai.fees", "Kokila fee assistant", "ai", depends=("ai.kokila", "finance.fees")),
    F("ai.management", "Kokila management assistant", "ai", depends=("ai.kokila",)),
    F("ai.learning", "Kokila learning assistant", "ai", depends=("ai.kokila", "lms.core")),
    F("ai.migration", "AI mapping suggestions", "ai", depends=("ai.kokila", "migration.core")),
    # Migration
    F("migration.core", "Migration Centre", "migration", depends=("core.tenancy",)),
    F("migration.ocr", "OCR import", "migration", depends=("migration.core",), provider="ocr"),
    F("migration.connectors", "Legacy connectors", "migration", depends=("migration.core",)),
    F("migration.delta", "Delta sync and cutover", "migration", depends=("migration.core",)),
    # Integrations
    F("integration.biometric", "Biometric/RFID devices", "integrations", provider="biometric"),
    F("integration.tally", "Tally export", "integrations", depends=("finance.accounts",)),
    F("integration.signature", "Digital signature", "integrations", provider="signature"),
    F("integration.gov", "Government/regulatory exports", "integrations", depends=("student.master",)),
    F("integration.meetings", "Meetings provider", "integrations", provider="meetings"),
    # Delivery
    F("mobile.native", "Role-based mobile app", "mobile"),
    F("mobile.offline", "Offline operations", "mobile", depends=("mobile.native",)),
    F("analytics.advanced", "Advanced analytics", "analytics", depends=("studio.reports",)),
    F("export.scheduled", "Scheduled exports", "analytics", depends=("studio.reports",)),
]

BY_KEY: dict[str, Feature] = {f.key: f for f in FEATURES}


def validate_registry() -> None:
    seen: set[str] = set()
    for f in FEATURES:
        if f.key in seen:
            raise ValueError(f"duplicate feature key {f.key}")
        seen.add(f.key)
        for d in f.depends:
            if d not in BY_KEY:
                raise ValueError(f"{f.key} depends on unknown {d}")
            dep = BY_KEY[d]
            if f.edition == "both" and dep.edition != "both":
                raise ValueError(f"{f.key} (both) cannot depend on edition-only {d}")
    detect_cycle({f.key: list(f.depends) for f in FEATURES})


def detect_cycle(graph: dict[str, list[str]]) -> None:
    state: dict[str, int] = {}

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 1:
            raise ValueError("dependency cycle: " + " -> ".join([*path, n]))
        if state.get(n) == 2:
            return
        state[n] = 1
        for m in graph.get(n, []):
            visit(m, [*path, n])
        state[n] = 2

    for k in graph:
        visit(k, [])


def closure(key: str) -> set[str]:
    out: set[str] = set()
    stack = [key]
    while stack:
        k = stack.pop()
        for d in BY_KEY[k].depends:
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def dependents(key: str) -> set[str]:
    return {f.key for f in FEATURES if key in closure(f.key)}


validate_registry()
