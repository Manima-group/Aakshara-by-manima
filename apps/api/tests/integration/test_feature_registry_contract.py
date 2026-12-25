"""Feature registry contract (V4-31, V4-32): the code registry carries every key from the specification's registry
tables with its edition and prerequisites, is written to the database by migrations (not only by the demo seed),
no code checks a feature key the registry does not know, and a plan never grants role permissions."""
from __future__ import annotations

import pathlib
import re

from sqlalchemy import text

from aakshara.registry.features import BY_KEY, FEATURES, validate_registry

BOTH = """core.identity core.tenancy core.rbac core.audit core.export saas.subscription student.master academics.structure
guardian.access admissions.crm admissions.public admissions.entrance admissions.seats academics.attendance
academics.timetable academics.rollover academics.leave academics.diary academics.ptm academics.exams exams.vault
exams.revaluation exams.online lms.core lms.content lms.assignments lms.quiz lms.grade_sync lms.live lms.offline
lms.ai_tutor lms.peer lms.interop lms.gamification lms.virtual_lab finance.ledger finance.fees finance.offline
finance.pay finance.qr finance.flex finance.autopay finance.credit finance.collect finance.accounts finance.reconcile
finance.refund finance.budget documents.receipts documents.studio documents.print documents.thermal documents.bulk
documents.whatsapp documents.verify documents.whitelabel people.hr people.recruit people.attendance people.payroll
people.self_service campus.transport campus.gps campus.gate campus.visitors campus.hostel campus.mess campus.library
campus.digital_library campus.canteen campus.pos campus.stores campus.inventory campus.procurement campus.facilities
campus.maintenance campus.sports campus.events campus.lost_found student.health student.counselling student.support
student.portfolio studio.forms studio.fields studio.workflow studio.automation studio.reports studio.dashboard
studio.website connect.email connect.sms connect.whatsapp connect.push connect.helpdesk ai.kokila ai.admissions ai.fees
ai.management ai.learning ai.migration migration.core migration.ocr migration.connectors migration.delta
integration.biometric integration.tally integration.signature integration.gov integration.meetings mobile.native
mobile.offline analytics.advanced export.scheduled career.alumni""".split()
COLLEGE = "academics.credits academics.obe academics.affiliation career.placements career.internships career.research career.accreditation".split()
# "Dependencies / conditions" column of the registry tables
NEEDS = {"campus.mess": "campus.hostel", "lms.grade_sync": "academics.exams", "documents.receipts": "finance.ledger",
         "campus.gps": "campus.transport", "people.payroll": "people.hr", "finance.fees": "finance.ledger",
         "finance.pay": "finance.fees", "admissions.crm": "student.master", "academics.attendance": "academics.structure",
         "academics.exams": "academics.structure", "lms.core": "academics.structure", "finance.flex": "finance.fees"}
CORE = {"core.identity", "core.tenancy", "core.rbac", "core.audit", "core.export", "saas.subscription"}


def _closure(k: str) -> set[str]:
    out, todo = set(), list(BY_KEY[k].depends)
    while todo:
        d = todo.pop()
        if d not in out:
            out.add(d)
            todo.extend(BY_KEY[d].depends)
    return out


def test_registry_matches_the_specification_tables():
    validate_registry()
    assert len({f.key for f in FEATURES}) == len(FEATURES)
    for k in BOTH:
        assert k in BY_KEY and BY_KEY[k].edition == "both", k
    for k in COLLEGE:
        assert k in BY_KEY and BY_KEY[k].edition == "college", k
    for k, need in NEEDS.items():
        assert need in _closure(k), (k, need)
    assert {k for k, f in BY_KEY.items() if f.core} == CORE  # mandatory safeguards are core-protected
    for f in FEATURES:  # every key is an immutable dotted namespace key
        assert re.fullmatch(r"[a-z]+(\.[a-z_]+)+", f.key), f.key


def test_registry_is_written_by_migrations_and_matches_code(owner_db):
    rows = dict(owner_db.execute(text("SELECT key, edition FROM feature_definition")).all())
    assert rows == {f.key: f.edition for f in FEATURES}
    deps = set(owner_db.execute(text("SELECT feature_key, depends_on FROM feature_dependency")).all())
    assert deps == {(f.key, d) for f in FEATURES for d in f.depends}
    env = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "env.py"
    assert "_sync_registry_at_head(connection)" in env.read_text()  # runs on every upgrade, not only the demo seed


def test_no_code_checks_an_unregistered_feature_key():
    root = pathlib.Path(__file__).resolve().parents[2] / "aakshara"
    found: set[str] = set()
    pat = re.compile(r"""(?:\.feature|require_feature|_check_feature|access|set_feature)\(\s*["']([a-z]+\.[a-z_]+)["']""")
    const = re.compile(r"""^[A-Z_]{2,} = ["']([a-z]+\.[a-z_]+)["']$""", re.M)
    for p in root.rglob("*.py"):
        src = p.read_text()
        found |= set(pat.findall(src))
        if "access(" in src:
            found |= {k for k in const.findall(src) if k.split(".")[0] in {f.domain for f in FEATURES} | {k.split(".")[0] for k in BY_KEY}}
    unknown = sorted(k for k in found if k not in BY_KEY and not k.startswith(("platform.",)))
    assert len(found) > 50 and not unknown, unknown


def test_a_plan_grants_features_never_role_permissions(login):
    t = login("teacher@school-a.example")
    caps = t.get("/api/v1/me/capabilities").json()
    assert caps["features"]["finance.fees"]["state"] == "enabled"  # the plan has fees
    assert isinstance(caps["config_version"], int)  # one resolver; every state comes with its reason and version
    assert all(v["state"] and v["reason"] for v in caps["features"].values()) and set(caps["features"]) == set(BY_KEY)
    r = t.post("/api/v1/finance/invoices", json={"student_id": "00000000-0000-0000-0000-000000000000",
                                                 "lines": [{"fee_head": "MISC", "amount_minor": 100}]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"


def _preview(o, slug, key, mode):
    t = next(t for t in o.get("/api/v1/platform/tenants").json() if t["slug"] == slug)
    return o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                  json={"changes": [{"feature_key": key, "mode": mode}], "expected_version": t["config_version"]})


def test_foundations_cannot_be_switched_off_under_enabled_modules(login):
    o = login("owner@manima.example", portal="platform")
    r = _preview(o, "school-b", "academics.structure", "off")
    assert r.status_code == 409 and r.json()["error"]["code"] == "dependents_enabled", r.text
    assert "academics.attendance" in r.json()["error"]["details"]["dependents"]
    assert _preview(o, "school-b", "student.master", "off").json()["error"]["code"] == "dependents_enabled"
    # a non-foundation that would strand modules needs a second approver and lists what it hides
    pv = _preview(o, "college-c", "lms.core", "off").json()
    assert pv["requires_second_approval"] is True and "lms.content" in pv["impacts"]["newly_hidden_dependents"]


def test_provider_readiness_gates_live_actions_not_history(login, owner_db):
    from aakshara.modules.entitlements import resolver
    tid = owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-a'")).scalar()
    acc = login("accounts@school-a.example")
    pays = acc.get("/api/v1/finance/payments", params={"limit": 5})
    assert pays.status_code == 200
    sid = owner_db.execute(text("SELECT id::text FROM student WHERE tenant_id = :t ORDER BY admission_no LIMIT 1"),
                           {"t": tid}).scalar()
    before = owner_db.execute(text("SELECT state FROM provider_readiness WHERE tenant_id = :t AND provider = 'payments'"),
                              {"t": tid}).scalar()
    owner_db.execute(text("UPDATE provider_readiness SET state = 'not_configured' WHERE tenant_id = :t AND provider = 'payments'"),
                     {"t": tid})
    owner_db.commit()
    resolver.invalidate(tid)
    try:
        import uuid
        r = acc.post("/api/v1/finance/orders", json={"student_id": sid}, headers={"Idempotency-Key": uuid.uuid4().hex})
        assert r.status_code in (409, 503) and r.json()["error"]["code"] in ("provider_not_ready", "feature_not_enabled"), r.text
        assert acc.get("/api/v1/finance/payments", params={"limit": 5}).status_code == 200  # history stays readable
        assert acc.get(f"/api/v1/finance/students/{sid}/balance").status_code == 200
    finally:
        owner_db.execute(text("UPDATE provider_readiness SET state = :s WHERE tenant_id = :t AND provider = 'payments'"),
                         {"t": tid, "s": before})
        owner_db.commit()
        resolver.invalidate(tid)
