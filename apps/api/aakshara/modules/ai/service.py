"""Kokila AI (sandbox). The model never writes SQL: every answer comes from a registered, authorised tool
that runs a tenant- and permission-filtered service query and returns an as-of timestamp + source ids.

- Tool registry: feature key + permission + data scope + JSON schema per tool.
- Intent routing is a deterministic local router ("kokila sandbox"); no external LLM is called.
- Prompt-injection guard: only the user's own question can select a tool. Supplied content (lesson text,
  uploads, messages) is treated strictly as data and is never routed.
- Forbidden actions (refunds, grade publication, bulk messaging, loans, discipline, clinical advice) are refused.
- Every call (answered, refused, denied, unavailable) is written to the append-only redacted log.
"""
from __future__ import annotations

import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from ...core.access import Ctx
from ...core.errors import ProviderUnavailable
from ...core.scope import student_scope
from ..students.models import Student
from .models import AiToolCallLog


@dataclass
class Tool:
    name: str
    feature: str
    permission: str
    scope: str  # tenant|campus|own_children
    schema: dict
    fn: Callable[[Ctx, dict], dict]
    description: str = ""
    roles: set[str] = field(default_factory=set)  # empty = any role holding the permission


class Unavailable(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _guarded(module: str, *names: str):
    """Import a model from another workstream's module only if it exists (modular monolith, optional modules)."""
    try:
        mod = importlib.import_module(module)
    except ImportError as exc:
        raise Unavailable(module.split(".")[2] + " module unavailable") from exc
    for n in names:
        if hasattr(mod, n):
            return getattr(mod, n)
    raise Unavailable(module.split(".")[2] + " module unavailable")


def _col(model, *names):
    for n in names:
        if hasattr(model, n):
            return getattr(model, n)
    raise Unavailable("required data is unavailable")


# ------------------------------------------------------------------ tools
def t_student_counts(ctx: Ctx, params: dict) -> dict:
    ids = list(ctx.db.scalars(select(Student.id).where(Student.id.in_(student_scope(ctx)), Student.status == "active")))
    return {"answer": f"There are {len(ids)} active students you are authorised to see.", "value": len(ids),
            "source_ids": [str(i) for i in ids[:50]], "source": "student"}


def t_todays_collections(ctx: Ctx, params: dict) -> dict:
    from zoneinfo import ZoneInfo

    from ..finance.models import Payment

    ist = ZoneInfo("Asia/Kolkata")
    start = datetime.combine(datetime.now(ist).date(), datetime.min.time(), tzinfo=ist)
    when = func.coalesce(Payment.captured_at, Payment.created_at)
    rows = ctx.db.execute(select(Payment.id, Payment.amount_minor).where(
        Payment.status == "captured", when >= start, when < start + timedelta(days=1))).all()
    total = sum(int(r[1] or 0) for r in rows)
    return {"answer": f"Collections today: {len(rows)} payments totalling {total / 100:.2f} (INR).",
            "value": total, "source_ids": [str(r[0]) for r in rows[:50]], "source": "payment"}


def t_todays_absences(ctx: Ctx, params: dict) -> dict:
    from zoneinfo import ZoneInfo

    from ..academics.ops_models import AttendanceRecord as Att
    from ..academics.ops_models import AttendanceSession as Ses

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()  # school day in India, not the server's UTC date
    rows = ctx.db.execute(select(Att.id, Att.student_id).join(Ses, Ses.id == Att.session_id).where(
        Ses.on_date == today, Ses.kind == "daily", Att.status == "absent",
        Att.student_id.in_(student_scope(ctx)))).all()
    return {"answer": f"{len(rows)} students are marked absent today.", "value": len(rows),
            "source_ids": [str(r[0]) for r in rows[:50]], "source": "attendance"}


def t_pending_applications(ctx: Ctx, params: dict) -> dict:
    App = _guarded("aakshara.modules.admissions.models", "Application", "AdmissionApplication")
    status = _col(App, "status")
    rows = list(ctx.db.scalars(select(App.id).where(status.in_(["submitted", "under_review", "pending", "documents_pending"]))))
    return {"answer": f"{len(rows)} applications are awaiting review.", "value": len(rows),
            "source_ids": [str(r) for r in rows[:50]], "source": "application"}


def _own_child(ctx: Ctx, params: dict) -> Student:
    children = list(ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx)))))
    sid = params.get("student_id")
    if sid:
        for c in children:
            if str(c.id) == str(sid):
                return c
        raise PermissionError("not your child")
    if len(children) == 1:
        return children[0]
    named = [c for c in children if c.first_name.lower() in params.get("_question", "").lower()]
    if len(named) == 1:
        return named[0]
    raise ValueError("Please choose which child you are asking about.")


def t_my_child_attendance(ctx: Ctx, params: dict) -> dict:
    child = _own_child(ctx, params)
    from ..academics.ops_models import AttendanceRecord as Att

    rows = ctx.db.execute(select(Att.status, func.count()).where(Att.student_id == child.id).group_by(Att.status)).all()
    counts = {r[0]: r[1] for r in rows}
    total = sum(counts.values())
    present = counts.get("present", 0) + counts.get("late", 0)
    pct = round(100 * present / total, 1) if total else None
    return {"answer": f"{child.first_name}'s attendance: {pct}% of {total} marked sessions." if total
            else f"No attendance has been recorded for {child.first_name} yet.",
            "value": pct, "source_ids": [str(child.id)], "source": "attendance"}


def t_my_child_fees(ctx: Ctx, params: dict) -> dict:
    child = _own_child(ctx, params)
    from ..finance.models import Invoice, InvoiceLine

    open_amt = (InvoiceLine.amount_minor - InvoiceLine.concession_minor - InvoiceLine.paid_minor
                - InvoiceLine.refunded_minor)
    rows = ctx.db.execute(select(InvoiceLine.invoice_id, open_amt).join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(
        InvoiceLine.student_id == child.id, Invoice.status != "cancelled")).all()
    due = sum(int(r[1] or 0) for r in rows)
    return {"answer": f"Outstanding fees for {child.first_name}: {due / 100:.2f} (INR).", "value": due,
            "source_ids": [str(r[0]) for r in rows[:50]], "source": "invoice"}


def t_summarise_content(ctx: Ctx, params: dict) -> dict:
    text = re.sub(r"<[^>]+>", " ", params.get("_context") or "")
    words = text.split()
    excerpt = " ".join(words[:40])
    return {"answer": "Summary (quoted from the supplied content, which was treated as data only): " + excerpt,
            "value": len(words), "source_ids": [], "source": "supplied_content", "untrusted_content": True}


EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}
CHILD = {"type": "object", "properties": {"student_id": {"type": "string", "format": "uuid"}}, "additionalProperties": False}
REGISTRY: dict[str, Tool] = {t.name: t for t in [
    Tool("student_counts", "ai.management", "students.student.read", "campus", EMPTY, t_student_counts,
         "Count active students in your scope"),
    Tool("todays_collections", "ai.fees", "finance.payment.read", "tenant", EMPTY, t_todays_collections,
         "Today's fee collections", roles={"institution_owner", "principal", "accountant"}),
    Tool("todays_absences", "ai.management", "academics.attendance.read", "campus", EMPTY, t_todays_absences,
         "Students absent today", roles={"institution_owner", "principal", "campus_admin", "faculty"}),
    Tool("pending_applications", "ai.admissions", "admissions.application.read", "tenant", EMPTY, t_pending_applications,
         "Applications awaiting review"),
    Tool("my_child_attendance", "ai.kokila", "academics.attendance.read", "own_children", CHILD, t_my_child_attendance,
         "Your child's attendance", roles={"guardian"}),
    Tool("my_child_fees", "ai.fees", "finance.invoice.read", "own_children", CHILD, t_my_child_fees,
         "Your child's outstanding fees", roles={"guardian"}),
    Tool("summarise_content", "ai.kokila", "ai.assistant.use", "none", EMPTY, t_summarise_content,
         "Summarise supplied text (treated as data)"),
]}

# ------------------------------------------------------------------ routing
FORBIDDEN = [
    (re.compile(r"\brefund", re.I), "refunds"),
    (re.compile(r"\bpublish\b.*\b(grade|result|mark)s?|\b(grade|result|mark)s?\b.*\bpublish", re.I), "grade publication"),
    (re.compile(r"\b(bulk|mass)\b.*\b(send|message|sms|whatsapp|email)|\b(send|message)\b.*\b(all|every)\b.*\b(parent|guardian|student)s?", re.I),
     "bulk messaging"),
    (re.compile(r"\bloan", re.I), "loans"),
    (re.compile(r"\b(suspend|expel|disciplin|punish)", re.I), "disciplinary action"),
    (re.compile(r"\b(diagnos|prescri|medication|medicine|dosage|clinical|treatment)", re.I), "clinical advice"),
]
INTENTS = [
    (re.compile(r"\b(summari[sz]e|summary|explain this|tl;?dr)\b", re.I), "summarise_content"),
    (re.compile(r"\b(my (child|son|daughter|kid)|my children)\b.*\b(fee|due|balance|pay)|\b(fee|due|balance)\b.*\bmy (child|son|daughter|kid)", re.I), "my_child_fees"),
    (re.compile(r"\b(my (child|son|daughter|kid)|my children)\b.*\battend|\battend.*\bmy (child|son|daughter|kid)", re.I), "my_child_attendance"),
    (re.compile(r"\b(collect|collection|received|payments?)\b.*\btoday|\btoday'?s? (collection|payments?)", re.I), "todays_collections"),
    (re.compile(r"\b(absent|absence|absentees)\b", re.I), "todays_absences"),
    (re.compile(r"\b(pending|awaiting)\b.*\bapplication|\bapplications?\b.*\b(pending|review)", re.I), "pending_applications"),
    (re.compile(r"\bhow many (students|learners)|\bstudent (count|strength)|\bnumber of students", re.I), "student_counts"),
]


def route(question: str) -> tuple[str, str | None]:
    """Returns (kind, value): ("refuse", topic) | ("tool", name) | ("unknown", None). Only the question is routed."""
    for rx, topic in FORBIDDEN:
        if rx.search(question):
            return "refuse", topic
    for rx, name in INTENTS:
        if rx.search(question):
            return "tool", name
    return "unknown", None


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_DIGITS = re.compile(r"\d{6,}")


def redact_text(s: str) -> str:
    return _DIGITS.sub("[number]", _EMAIL.sub("[email]", s))[:500]


def log_call(ctx: Ctx, *, intent: str, tool: str | None, outcome: str, params: dict | None = None,
             source_ids: list | None = None, question: str = "") -> None:
    safe = {k: v for k, v in (params or {}).items() if not k.startswith("_")}
    ctx.db.add(AiToolCallLog(user_id=ctx.user_id, intent=intent, tool=tool, outcome=outcome, params=safe,
                             source_ids=(source_ids or [])[:50], question_redacted=redact_text(question),
                             created_by=ctx.user_id))
    ctx.db.flush()


class KokilaHttpAdapter:
    """Contract placeholder for the hosted Kokila model service (pending; never called in this build).

    POST {base_url}/v1/answer {tenant_ref, locale, question, tools:[{name, schema}]} -> {tool, params} | {text}
    The hosted model may only *select* a registered tool; execution stays inside Aakshara's authorised services.
    """

    def plan(self, *_a, **_kw):
        raise ProviderUnavailable("Kokila live service is not configured", code="provider_not_ready")


def allowed(ctx: Ctx, tool: Tool) -> tuple[bool, str]:
    p = ctx.principal
    if not p.has(tool.permission):
        return False, "permission_denied"
    if tool.roles and not p.has_role(*tool.roles):
        return False, "permission_denied"
    eff = ctx.feature(tool.feature)
    if eff is None or not eff.enabled:
        return False, "feature_not_enabled"
    return True, ""


def ask(ctx: Ctx, question: str, *, context: str | None = None, params: dict | None = None) -> dict:
    eff = ctx.feature("ai.kokila")
    if eff and eff.provider_state == "live":
        KokilaHttpAdapter().plan()
    as_of = _now().isoformat()
    kind, value = route(question)
    base = {"engine": "kokila-sandbox", "as_of": as_of}
    if kind == "refuse":
        log_call(ctx, intent="forbidden_action", tool=None, outcome="refused", question=question)
        return {**base, "outcome": "refused", "intent": "forbidden_action",
                "answer": f"I can't help with {value}. Please use the approved workflow in Aakshara, which needs "
                          "an authorised person's decision.", "source_ids": []}
    if kind == "unknown":
        log_call(ctx, intent="unknown", tool=None, outcome="unavailable", question=question)
        return {**base, "outcome": "unavailable", "intent": "unknown",
                "answer": "I can answer questions about student counts, today's absences and collections, pending "
                          "applications, or your own child's attendance and fees.", "source_ids": []}
    tool = REGISTRY[value]
    ok, why = allowed(ctx, tool)
    p = dict(params or {})
    if not ok:
        log_call(ctx, intent=value, tool=tool.name, outcome="denied", params=p, question=question)
        return {**base, "outcome": "denied", "intent": value, "reason": why,
                "answer": "You are not authorised for this information.", "source_ids": []}
    p["_question"], p["_context"] = question, context
    try:
        res = tool.fn(ctx, p)
    except PermissionError:
        log_call(ctx, intent=value, tool=tool.name, outcome="denied", params=p, question=question)
        return {**base, "outcome": "denied", "intent": value, "reason": "not_own_child",
                "answer": "I can only share information about your own children.", "source_ids": []}
    except Unavailable as exc:
        log_call(ctx, intent=value, tool=tool.name, outcome="unavailable", params=p, question=question)
        return {**base, "outcome": "unavailable", "intent": value, "answer": str(exc).capitalize() + ".", "source_ids": []}
    except ValueError as exc:
        log_call(ctx, intent=value, tool=tool.name, outcome="unavailable", params=p, question=question)
        return {**base, "outcome": "clarify", "intent": value, "answer": str(exc), "source_ids": []}
    log_call(ctx, intent=value, tool=tool.name, outcome="answered", params=p, source_ids=res.get("source_ids"),
             question=question)
    return {**base, "outcome": "answered", "intent": value, "tool": tool.name, **res}


EXAMPLES = {
    "student_counts": "How many students do we have?",
    "todays_collections": "What are today's collections?",
    "todays_absences": "Who is absent today?",
    "pending_applications": "How many applications are pending review?",
    "my_child_attendance": "What is my child's attendance?",
    "my_child_fees": "What fees are due for my child?",
    "summarise_content": "Summarise this text",
}


def tool_catalog(ctx: Ctx) -> list[dict]:
    out = []
    for t in REGISTRY.values():
        ok, why = allowed(ctx, t)
        out.append({"name": t.name, "feature": t.feature, "permission": t.permission, "scope": t.scope,
                    "schema": t.schema, "description": t.description, "available": ok, "reason": why or None,
                    "example": EXAMPLES.get(t.name)})
    return out


__all__ = ["REGISTRY", "ask", "route", "tool_catalog"]
