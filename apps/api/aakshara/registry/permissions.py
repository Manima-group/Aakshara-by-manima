"""Permission registry and default role grants (V4-30).

Permission key = domain.resource.action. Default deny. A plan/feature grant never grants a permission;
roles never grant features. Contextual predicates (own child, assigned class, campus) are enforced in
services. Roles are assigned per tenant membership; privileged roles require MFA.
"""
from __future__ import annotations

from fnmatch import fnmatch

RESOURCES: dict[str, dict[str, tuple[str, ...]]] = {
    "platform": {
        "tenant": ("read", "create", "update", "administer"),
        "feature": ("read", "administer", "approve"),
        "plan": ("read", "administer"),
        "billing": ("read", "create", "reverse", "administer"),
        "crm": ("read", "create", "update"),
        "reseller": ("read", "administer"),
        "support": ("read", "create", "update", "access_grant"),
        "migration": ("read", "administer"),
        "audit": ("read", "export"),
        "provider": ("read", "administer"),
        "release": ("read", "administer"),
        "queue": ("read", "administer"),
    },
    "tenancy": {
        "campus": ("read", "create", "update"),
        "member": ("read", "create", "update", "administer"),
        "settings": ("read", "update"),
        "branding": ("read", "update", "publish"),
        "entitlement": ("read", "request"),
        "data": ("export",),
        "retention": ("read", "propose", "approve"),  # V4-34.02: approve = qualified owner, not the proposer
    },
    "audit": {"event": ("read", "export")},
    "students": {
        "student": ("read", "create", "update", "export", "transfer"),
        "guardian": ("read", "create", "update"),
        "sensitive": ("read", "update"),  # custody/identity fields
        "service": ("read", "create", "update", "approve"),
        "health": ("read", "create", "update"),
        "counselling": ("read", "create", "update"),
        "discipline": ("read", "create", "administer"),  # detail limited further to the principal (D-DISC-01)
        "checkup": ("read",),  # a family's own checkup results (published campaigns only)
        "portfolio": ("read", "create", "verify"),  # achievements and portfolio (D-PORT-01)
    },
    "admissions": {
        "lead": ("read", "create", "update", "export", "configure"),
        "application": ("read", "create", "update", "review", "approve"),
        "seat": ("read", "administer", "reserve"),
        "offer": ("read", "create", "approve"),
        "enrollment": ("create",),
    },
    "academics": {
        "structure": ("read", "administer"),
        "attendance": ("read", "create", "correct", "approve", "self_mark"),
        "lesson_plan": ("read", "create", "approve"),
        "affiliation": ("read", "administer"),
        "timetable": ("read", "administer", "publish"),
        "rollover": ("read", "administer", "approve"),
        "leave": ("read", "create", "approve"),
        "diary": ("read", "create"),
        "ptm": ("read", "create", "update"),
        "year": ("read", "administer", "reopen"),
        "credits": ("read", "administer", "approve"),
        "obe": ("read", "administer", "approve"),
    },
    "exams": {
        "exam": ("read", "administer"),
        "vault": ("read", "author", "review", "release"),
        "marks": ("read", "enter", "moderate"),
        "result": ("read", "publish"),
        "revaluation": ("read", "request", "decide"),
        "evaluation": ("read", "evaluate", "administer"),
    },
    "lms": {
        "course": ("read", "author", "publish", "administer"),
        "enrollment": ("read", "administer"),
        "assignment": ("read", "create", "submit", "grade"),
        "quiz": ("read", "create", "attempt", "grade"),
        "gradebook": ("read", "publish", "sync"),
        "discussion": ("read", "post", "moderate"),
    },
    "finance": {
        "fee": ("read", "administer"),
        "invoice": ("read", "create", "adjust", "approve", "export"),
        "payment": ("read", "collect", "reverse", "approve"),
        "order": ("read", "create"),
        "refund": ("read", "request", "approve"),
        "ledger": ("read", "post", "approve", "export"),
        "reconcile": ("read", "administer"),
        "close": ("read", "administer", "reopen"),
        "flex": ("read", "administer"),
        "credit": ("read", "administer"),
        "cashier": ("read", "operate", "approve"),
        "budget": ("read", "administer", "approve"),
        "writeoff": ("read", "request", "approve"),
        "pettycash": ("read", "operate", "approve"),
        "limit": ("read", "administer"),
    },
    "documents": {
        "receipt": ("read", "print", "send", "reissue", "cancel"),
        "template": ("read", "author", "approve", "publish"),
        "issue": ("read", "create", "approve", "revoke"),
        "job": ("read", "create"),
    },
    "people": {
        "employee": ("read", "create", "update"),
        "salary": ("read", "administer"),
        "payroll": ("read", "run", "approve", "lock"),
        "leave": ("read", "create", "approve"),
        "recruit": ("read", "administer"),
        "attendance": ("read", "create", "approve"),
        "self": ("read", "update"),
    },
    "campus": {
        "transport": ("read", "administer", "operate"),
        "gate": ("read", "operate", "administer", "pass_request", "pass_approve"),
        "hostel": ("read", "administer", "operate"),
        "library": ("read", "administer", "operate"),
        "canteen": ("read", "administer", "operate"),
        "inventory": ("read", "administer", "operate", "approve"),
        "procurement": ("read", "request", "approve", "receive"),
        "facility": ("read", "book", "administer"),
        "maintenance": ("read", "create", "administer"),
        "event": ("read", "administer", "register"),
        "lost_found": ("read", "create", "administer"),
        "postal": ("read", "operate"),
        "lab": ("read", "operate", "administer"),
        "cctv": ("read", "operate", "administer", "approve"),
    },
    "career": {
        "placement": ("read", "administer", "apply"),
        "internship": ("read", "administer"),
        "alumni": ("read", "administer"),
        "research": ("read", "administer"),
        "accreditation": ("read", "administer"),
    },
    "studio": {
        "form": ("read", "author", "publish", "respond"),
        "field": ("read", "administer"),
        "workflow": ("read", "author", "publish", "decide", "start"),
        "automation": ("read", "author", "publish"),
        "report": ("read", "author", "run", "export"),
        "dashboard": ("read", "author", "publish"),
        "website": ("read", "author", "publish"),
    },
    "connect": {
        "message": ("read", "send", "approve_bulk"),
        "template": ("read", "administer"),
        "ticket": ("read", "create", "update", "administer"),
        "notice": ("read", "publish"),
        "preference": ("read", "update"),
        "kb": ("read", "administer"),
        "birthday": ("read", "send"),
    },
    "ai": {"assistant": ("use", "administer")},
    "migration": {"project": ("read", "administer", "approve", "execute")},
    "integration": {"connection": ("read", "administer")},
    # W2 additions (append-only)
    "regulatory": {"export": ("read", "generate"), "template": ("read", "administer")},
}

# W4 additions (People/Campus/Career)
RESOURCES["people"]["expense"] = ("read", "create", "approve")
RESOURCES["people"]["appraisal"] = ("read", "administer")

PERMISSIONS: list[str] = sorted(
    f"{d}.{r}.{a}" for d, res in RESOURCES.items() for r, acts in res.items() for a in acts
)
PERMISSION_SET = frozenset(PERMISSIONS)

PLATFORM_ROLES: dict[str, list[str]] = {
    "platform_owner": ["platform.*", "audit.event.read"],
    "platform_operator": ["platform.tenant.read", "platform.feature.read", "platform.feature.administer",
                          "platform.plan.read", "platform.provider.read", "platform.audit.read",
                          "platform.queue.read", "platform.queue.administer"],
    "platform_billing": ["platform.billing.*", "platform.plan.read", "platform.tenant.read", "platform.crm.*"],
    "platform_support": ["platform.support.*", "platform.tenant.read"],
    "platform_migration": ["platform.migration.*", "platform.tenant.read"],
    "platform_auditor": ["platform.*.read", "platform.audit.export"],
    "reseller": ["platform.crm.*", "platform.reseller.read"],
}
PRIVILEGED_PLATFORM_ROLES = set(PLATFORM_ROLES)  # all platform roles require MFA (SEC-14)

TENANT_ROLES: dict[str, list[str]] = {
    "institution_owner": ["*.*.read", "tenancy.*", "audit.event.*", "students.*", "admissions.*", "academics.*",
                           "exams.exam.*", "exams.result.read", "lms.course.read", "finance.*", "documents.*",
                           "people.*", "campus.*", "career.*", "studio.*", "connect.*", "ai.assistant.*",
                           "migration.project.read", "migration.project.approve", "integration.*"],
    "principal": ["students.*", "admissions.*", "academics.*", "exams.exam.read", "exams.result.read",
                  "lms.course.read", "lms.gradebook.read", "finance.invoice.read", "finance.payment.read",
                  "documents.issue.*", "documents.receipt.read", "people.employee.read", "people.leave.*",
                  "campus.*.read", "studio.workflow.decide", "studio.report.*", "studio.dashboard.read",
                  "connect.*", "audit.event.read", "tenancy.campus.read", "tenancy.member.read",
                  "ai.assistant.use", "finance.refund.read", "finance.refund.approve", "finance.invoice.approve"],
    "campus_admin": ["students.student.*", "students.guardian.*", "admissions.*", "academics.structure.*",
                     "academics.attendance.read", "academics.timetable.*", "tenancy.campus.read",
                     "tenancy.member.read", "campus.*", "connect.notice.*", "studio.workflow.decide"],
    "hod": ["students.student.read", "academics.*.read", "academics.attendance.approve", "exams.marks.moderate",
            "exams.marks.read", "lms.course.*", "lms.gradebook.read", "studio.workflow.decide",
            "academics.credits.*", "academics.obe.*", "career.*.read", "studio.report.run", "studio.report.read",
            "studio.report.export"],
    "faculty": ["students.student.read", "academics.attendance.read", "academics.attendance.create",
                "academics.attendance.correct", "academics.timetable.read", "academics.diary.*", "academics.leave.read",
                "academics.leave.approve", "academics.ptm.*", "exams.marks.enter", "exams.marks.read",
                "exams.vault.author", "lms.course.read", "lms.course.author", "lms.assignment.*", "lms.quiz.create",
                "lms.quiz.read", "lms.quiz.grade", "lms.gradebook.read", "lms.gradebook.publish",
                "lms.discussion.*", "lms.enrollment.read", "studio.workflow.decide", "studio.form.respond",
                "people.self.*", "people.leave.create", "connect.ticket.create", "connect.ticket.read", "studio.report.run",
                "studio.report.read"],
    "exam_controller": ["exams.*", "academics.structure.read", "students.student.read", "documents.issue.create",
                        "documents.issue.read", "lms.gradebook.sync"],
    "accountant": ["finance.*", "documents.receipt.*", "documents.template.*", "documents.job.*",
                   "students.student.read", "students.guardian.read", "studio.report.*",
                   "integration.connection.read", "audit.event.read"],
    "cashier": ["finance.fee.read", "finance.invoice.read", "finance.payment.read", "finance.payment.collect",
                "finance.cashier.read", "finance.cashier.operate", "finance.refund.request", "finance.order.create",
                "documents.receipt.read", "documents.receipt.print", "documents.receipt.send",
                "students.student.read", "students.guardian.read"],
    "hr": ["people.employee.*", "people.recruit.*", "people.leave.*", "people.attendance.*", "people.self.*",
           "documents.issue.create"],
    "payroll": ["people.salary.*", "people.payroll.*", "people.employee.read"],
    "admission_counsellor": ["admissions.lead.read", "admissions.lead.create", "admissions.lead.update", "admissions.lead.export",
                             "admissions.application.read", "admissions.application.create",
                             "admissions.application.update", "admissions.seat.read", "admissions.offer.read"],
    # V4-06.04.03: reviewers assess applications and documents; they neither run leads nor approve seats/offers
    "admission_reviewer": ["admissions.application.read", "admissions.application.review", "admissions.seat.read",
                           "admissions.offer.read"],
    "transport_manager": ["campus.transport.*", "students.student.read"],
    "gate_security": ["campus.gate.read", "campus.gate.operate"],
    # Driver app: own routes and riders only (scoped in routes_transport and core.scope).
    "driver": ["campus.transport.read", "campus.transport.operate"],
    "clinic": ["students.health.*", "students.student.read"],
    "counsellor": ["students.counselling.*", "students.student.read"],
    "librarian": ["campus.library.*", "students.student.read"],
    "hostel_warden": ["campus.hostel.*", "students.student.read"],
    "store_manager": ["campus.inventory.*", "campus.canteen.*", "campus.procurement.receive",
                      "campus.procurement.read", "campus.procurement.request"],
    "placement_officer": ["career.placement.*", "career.internship.*", "career.alumni.*", "students.student.read"],
    "research_coordinator": ["career.research.*", "career.accreditation.*", "academics.obe.read"],
    "lms_coordinator": ["lms.*"],
    "auditor": ["*.*.read", "audit.event.export"],
    "migration_admin": ["migration.project.*"],
    "studio_admin": ["studio.*"],
    "guardian": ["students.student.read", "finance.invoice.read", "finance.payment.read", "finance.order.create",
                 "documents.receipt.read", "academics.attendance.read", "academics.timetable.read",
                 "academics.leave.create", "academics.leave.read", "academics.diary.read", "academics.ptm.read",
                 "exams.result.read", "lms.course.read", "lms.gradebook.read", "connect.ticket.create",
                 "connect.ticket.read", "campus.transport.read", "studio.form.respond"],
    "student": ["students.student.read", "academics.attendance.read", "academics.timetable.read", "exams.result.read",
                "lms.course.read", "lms.assignment.read", "lms.assignment.submit", "lms.quiz.read",
                "lms.quiz.attempt", "lms.gradebook.read", "lms.discussion.read", "lms.discussion.post",
                "career.placement.apply", "career.placement.read", "finance.invoice.read", "documents.receipt.read",
                "connect.ticket.create", "connect.ticket.read", "studio.form.respond", "exams.revaluation.request",
                "exams.revaluation.read"],
}
# W2 additions (append-only): regulatory exports for owner/principal; exam controller reads vault logs.
TENANT_ROLES["institution_owner"].append("regulatory.*")
TENANT_ROLES["principal"].append("regulatory.export.*")
# W5 (Studio) appended grants
for _role, _extra in {
    "faculty": ["studio.workflow.start", "studio.dashboard.read"],
    "principal": ["studio.workflow.start", "studio.workflow.read"],
    "campus_admin": ["studio.workflow.start"],
    "hod": ["studio.workflow.start", "studio.dashboard.read"],
    "guardian": ["studio.workflow.start"],
    "student": ["studio.workflow.start"],
    "accountant": ["studio.dashboard.read"],
}.items():
    TENANT_ROLES[_role] = [*TENANT_ROLES[_role], *_extra]
PRIVILEGED_TENANT_ROLES = {"institution_owner", "principal", "accountant", "exam_controller", "payroll",
                           "migration_admin", "campus_admin"}
SELF_SERVICE_ROLES = {"guardian", "student"}

# W3 (Learn/Connect/Kokila) append-only grants: self-service notice reading, own notification preferences,
# parent Kokila FAQ (own child only, enforced in service via core.scope).
for _r in ("guardian", "student", "faculty"):
    TENANT_ROLES[_r] += ["connect.notice.read", "connect.preference.read", "connect.preference.update"]
TENANT_ROLES["guardian"] += ["ai.assistant.use"]


# W4 role additions (append-only)
TENANT_ROLES["faculty"] += ["campus.facility.read", "campus.facility.book", "campus.maintenance.read",
                            "campus.maintenance.create", "people.expense.create", "campus.library.read"]
TENANT_ROLES["hr"] += ["people.expense.*", "people.appraisal.*"]
TENANT_ROLES["student"] += ["campus.library.read", "career.alumni.read", "campus.event.read", "campus.event.register"]
TENANT_ROLES["guardian"] += ["campus.event.read", "campus.event.register"]

# Gap build 2026-12-24: lesson planner, QR self check-in, post register, health checkups, knowledge base.
TENANT_ROLES["faculty"] += ["academics.lesson_plan.read", "academics.lesson_plan.create"]
TENANT_ROLES["campus_admin"] += ["academics.lesson_plan.read"]
TENANT_ROLES["student"] += ["academics.attendance.self_mark", "students.checkup.read"]
TENANT_ROLES["guardian"] += ["students.checkup.read"]
TENANT_ROLES["gate_security"] += ["campus.postal.read", "campus.postal.operate"]
TENANT_ROLES["exam_controller"] += ["academics.affiliation.read"]
for _r in TENANT_ROLES:
    if _r not in ("auditor",):
        TENANT_ROLES[_r] = [*TENANT_ROLES[_r], "connect.kb.read"]
# Gap build 2026-12-24 (second group): labs, on-screen evaluation, birthday wishes.
TENANT_ROLES["faculty"] += ["campus.lab.read", "campus.lab.operate", "exams.evaluation.evaluate",
                            "connect.birthday.read", "connect.birthday.send"]
TENANT_ROLES["hod"] += ["campus.lab.read", "exams.evaluation.evaluate", "connect.birthday.read", "connect.birthday.send"]
TENANT_ROLES["store_manager"] += ["campus.lab.*"]
TENANT_ROLES["hr"] += ["connect.birthday.read", "connect.birthday.send"]
TENANT_ROLES["gate_security"] += ["campus.cctv.read", "campus.cctv.operate"]
TENANT_ROLES["principal"] += ["campus.cctv.approve", "tenancy.retention.read", "tenancy.retention.propose"]
# Finance exceptions (V4-12.02.03/05): cashier keeps the petty cash book (D-FINEX-01).
TENANT_ROLES["cashier"] += ["finance.pettycash.read", "finance.pettycash.operate"]
TENANT_ROLES["principal"] += ["finance.writeoff.read", "finance.writeoff.approve", "finance.pettycash.read",
                              "finance.pettycash.approve", "finance.limit.read"]
# Discipline incidents (V4-07.04.03): teachers report, only the principal reads detail and closes (D-DISC-01).
TENANT_ROLES["faculty"] += ["students.discipline.create"]
# Lost & found (D-LOST-01): anyone in the school community can see found items and claim one; staff verify
for _r in ("faculty", "guardian", "student", "principal"):
    TENANT_ROLES[_r] += ["campus.lost_found.read", "campus.lost_found.create"]
# Maintenance (D-MAINT-01): students report problems too and see their own reports
TENANT_ROLES["student"] += ["campus.maintenance.read", "campus.maintenance.create"]
# Teams (D-TEAM-01): faculty coaches see events/teams; running a team is checked against club.coach_user_id
TENANT_ROLES["faculty"] += ["campus.event.read"]
TENANT_ROLES["hod"] += ["students.discipline.create"]
# Student gate passes (V4-15.02.02): teachers and families ask, the principal/campus admin approves (D-GATEPASS-01).
TENANT_ROLES["faculty"] += ["campus.gate.pass_request"]
TENANT_ROLES["guardian"] += ["campus.gate.pass_request"]
TENANT_ROLES["principal"] += ["campus.gate.pass_request", "campus.gate.pass_approve"]
# Achievements/portfolio (V4-07.04.02, D-PORT-01): teachers record, a different staff member verifies; families
# and students read verified entries; students may submit their own for verification.
TENANT_ROLES["faculty"] += ["students.portfolio.read", "students.portfolio.create"]
TENANT_ROLES["hod"] += ["students.portfolio.read", "students.portfolio.create", "students.portfolio.verify"]
TENANT_ROLES["guardian"] += ["students.portfolio.read"]
TENANT_ROLES["student"] += ["students.portfolio.read", "students.portfolio.create"]
# Canteen counter serves meal tokens and account sales to named students (D-MEAL-01; masked like other operational roles).
TENANT_ROLES["store_manager"] += ["students.student.read"]


def expand(patterns: list[str]) -> frozenset[str]:
    out = {p for p in PERMISSIONS for pat in patterns if fnmatch(p, pat)}
    # "*.*.read" style must not leak platform permissions to tenant roles
    return frozenset(out)


ROLE_PERMISSIONS: dict[str, frozenset[str]] = {}
for _r, _p in TENANT_ROLES.items():
    ROLE_PERMISSIONS[_r] = frozenset(x for x in expand(_p) if not x.startswith("platform."))
for _r, _p in PLATFORM_ROLES.items():
    ROLE_PERMISSIONS[_r] = expand(_p)


def permissions_for(roles: list[str]) -> frozenset[str]:
    out: set[str] = set()
    for r in roles:
        if r not in ROLE_PERMISSIONS:
            continue  # unknown role grants nothing
        out |= ROLE_PERMISSIONS[r]
    return frozenset(out)


def validate() -> None:
    for role, perms in ROLE_PERMISSIONS.items():
        if not perms:
            raise ValueError(f"role {role} grants nothing")
    # separation of duties: cashier cannot approve reversals/refunds
    assert "finance.payment.reverse" not in ROLE_PERMISSIONS["cashier"]
    assert "finance.refund.approve" not in ROLE_PERMISSIONS["cashier"]
    # guardian/student never get staff writes
    for r in SELF_SERVICE_ROLES:
        assert not any(p.endswith((".administer", ".approve", ".publish")) for p in ROLE_PERMISSIONS[r])
    # platform owner has no routine tenant student access
    assert not any(p.startswith("students.") for p in ROLE_PERMISSIONS["platform_owner"])


validate()
