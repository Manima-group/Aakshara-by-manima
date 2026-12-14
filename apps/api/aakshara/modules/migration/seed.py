"""Synthetic Migration Centre demo: a draft LegacySchoolERP project for School A with the preset mapping."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine import PRESETS
from .models import MappingVersion, MigrationProject


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, system in (("school-a", "legacy_school_erp_csv"), ("college-c", "college_sheet")):
        tid = tenants.get(slug)
        if tid is None or db.scalar(select(MigrationProject).where(MigrationProject.tenant_id == tid)):
            continue
        p = MigrationProject(tenant_id=tid, name=f"Demo import ({system})", source_system=system, status="draft",
                             checkpoint={}, inventory={})
        db.add(p)
        db.flush()
        db.add(MappingVersion(tenant_id=tid, project_id=p.id, version_no=1, rules=PRESETS[system]["rules"],
                              lookups=PRESETS[system]["lookups"]))
    db.flush()
