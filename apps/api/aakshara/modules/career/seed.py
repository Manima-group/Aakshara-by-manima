"""Synthetic employer CRM + one open placement drive for College C. Idempotent; owner role."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Employer, PlacementDrive


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    tid = tenants.get("college-c")
    if tid is None or db.scalar(select(Employer.id).where(Employer.tenant_id == tid).limit(1)):
        return
    e = Employer(tenant_id=tid, name="Krishna Softworks (synthetic)", sector="IT services", contact_name="Demo HR Contact",
                 contact_email="hr@krishna-softworks.example")
    e2 = Employer(tenant_id=tid, name="Godavari Finance (synthetic)", sector="Banking")
    db.add_all([e, e2])
    db.flush()
    db.add(PlacementDrive(tenant_id=tid, employer_id=e.id, role_title="Graduate Engineer Trainee",
                          eligible_program_codes=["BSC-CS"], min_semester=3, ctc_minor=45_000_000, drive_date=date(2027, 1, 20)))
    db.flush()
