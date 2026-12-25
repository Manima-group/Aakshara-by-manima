"""ERD conventions checked against the migrated database (V4-27): records are referenced by id (never by name),
nothing referenced by money or published academic history is deleted by cascade, tenant-local identifiers are
unique, and "one active" rules are partial unique indexes."""
from __future__ import annotations

from sqlalchemy import text


def _q(db, sql):
    db.rollback()
    return db.execute(text(sql)).all()


def test_references_are_by_id_and_never_cascade_deletes(owner_db):
    fks = _q(owner_db, "SELECT conrelid::regclass::text, pg_get_constraintdef(oid), confdeltype FROM pg_constraint "
                       "WHERE contype = 'f' AND connamespace = 'public'::regnamespace")
    assert len(fks) > 300
    by_name = [(t, d) for t, d, _ in fks if not any(f"({c})" in d.split("REFERENCES", 1)[1] for c in ("id", "key"))]
    assert by_name == []  # never name (or any natural attribute) as identity
    cascading = [(t, d) for t, d, rule in fks if rule in ("c", "n", "d")]
    assert cascading == []  # archive rather than delete: no ON DELETE CASCADE / SET NULL / SET DEFAULT


def test_tenant_local_identifiers_are_unique(owner_db):
    idx = {r[0]: r[1] for r in _q(owner_db, "SELECT indexrelid::regclass::text, pg_get_indexdef(indexrelid) FROM pg_index "
                                           "WHERE indisunique AND NOT indisprimary")}
    must = {"campus": "(tenant_id, code)", "academic_year": "(tenant_id, code)", "grade": "(tenant_id, code)",
            "program": "(tenant_id, code)", "subject": "(tenant_id, code)", "student": "(tenant_id, admission_no)",
            "adm_application": "(tenant_id, application_no)", "fee_invoice": "(tenant_id, number)",
            "receipt": "(tenant_id, number)", "guardian_student": "(tenant_id, guardian_id, student_id)",
            "lms_enrollment": "(tenant_id, course_id, student_id)"}
    for table, cols in must.items():
        assert any(f" ON public.{table} USING btree {cols}" in d for d in idx.values()), (table, cols)


def test_one_active_rules_are_partial_unique_indexes(owner_db):
    defs = {r[0]: r[1] for r in _q(owner_db, "SELECT indexrelid::regclass::text, pg_get_indexdef(indexrelid) FROM pg_index "
                                            "WHERE indisunique AND indpred IS NOT NULL")}
    # one active enrolment per student and year; one live offer per application; one student per application
    # (at most one approved conversion); one original receipt per payment
    for name, cols in (("uq_enrollment_active", "(tenant_id, student_id, academic_year_id)"),
                       ("uq_adm_offer_live", "(tenant_id, application_id)"),
                       ("uq_student_source_application", "(tenant_id, source_application_id)"),
                       ("uq_receipt_payment", "(tenant_id, payment_id)")):
        assert name in defs and cols in defs[name] and " WHERE " in defs[name], name


def test_guardian_links_carry_effective_dates_and_verification(owner_db):
    cols = {r[0] for r in _q(owner_db, "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                                       "AND table_name = 'guardian_student'")}
    assert {"valid_from", "valid_to", "verified", "can_view", "can_pay", "student_id", "guardian_id"} <= cols
    scoped = {r[0] for r in _q(owner_db, "SELECT pg_get_indexdef(indexrelid) FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid "
                                         "WHERE c.relname = 'student'")}
    assert any("(tenant_id, campus_id, status)" in d for d in scoped)  # index (tenant_id, campus_id, status)
