"""Document types and two tenant-specific published receipt templates (School A, College C)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..finance.seed import tenant_rls
from .models import DocumentTemplate, DocumentTemplateVersion, DocumentType
from .service import DOC_TYPES

SCHOOL_A_RECEIPT = {
    "page": "A5", "theme": {"primary": "#7A1F2B"},
    "blocks": [{"type": "heading", "path": "institution.name"}, {"type": "text", "text": "Fee Receipt - Parent copy"},
               {"type": "fields", "paths": ["document.number", "document.date"]},
               {"type": "fields", "paths": ["student.name", "student.admission_no", "student.class"]},
               {"type": "table", "rows_path": "lines"}, {"type": "total", "label": "Amount received"}, {"type": "words"},
               {"type": "fields", "paths": ["payment.mode", "payment.reference", "balance.remaining"]},
               {"type": "qr", "caption": "Scan to verify"}, {"type": "signature", "label": "Accounts office"}],
}
COLLEGE_C_RECEIPT = {
    "page": "A4", "theme": {"primary": "#0B4F6C"},
    "blocks": [{"type": "heading", "path": "institution.name"}, {"type": "field", "label": "Campus", "path": "institution.campus"},
               {"type": "heading", "text": "OFFICIAL FEE RECEIPT"},
               {"type": "fields", "paths": ["document.number", "document.date", "academic_year"]},
               {"type": "fields", "paths": ["student.name", "student.admission_no"]},
               {"type": "table", "rows_path": "lines"}, {"type": "total", "label": "Total received"}, {"type": "words"},
               {"type": "fields", "paths": ["payment.mode", "payment.reference"]},
               {"type": "fields", "paths": ["balance.paid_to_date", "balance.remaining"]},
               {"type": "qr", "caption": "Verify at the college portal"}, {"type": "signature", "label": "Registrar (Finance)"}],
}
TENANT_TEMPLATES = {"school-a": ("School A receipt", SCHOOL_A_RECEIPT), "college-c": ("College C receipt", COLLEGE_C_RECEIPT)}


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, tid in tenants.items():
        with tenant_rls(db, tid):
            if db.scalar(select(DocumentType.id)):
                continue
            for code, (name, prefix, approval) in DOC_TYPES.items():
                db.add(DocumentType(tenant_id=tid, code=code, name=name, numbering_prefix=prefix,
                                    requires_approval=approval, allowed_fields=[]))
            if slug in TENANT_TEMPLATES:
                name, schema = TENANT_TEMPLATES[slug]
                t = DocumentTemplate(tenant_id=tid, doc_type="fee_receipt", name=name, language="en",
                                     page_size=schema["page"])
                db.add(t)
                db.flush()
                db.add(DocumentTemplateVersion(tenant_id=tid, template_id=t.id, version_no=1, status="published",
                                               schema=schema, published_at=datetime.now(UTC)))
            db.flush()
