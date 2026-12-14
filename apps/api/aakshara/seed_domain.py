"""Domain seed data (extended per checkpoint). Runs as owner role (RLS not applied to owner)."""
from __future__ import annotations

import importlib
import uuid

from sqlalchemy.orm import Session

# Order matters: students/academics first, then modules that reference them.
SEEDERS = [
    "aakshara.modules.students.seed",
    "aakshara.modules.admissions.seed",
    "aakshara.modules.exams.seed",
    "aakshara.modules.finance.seed",
    "aakshara.modules.documents.seed",
    "aakshara.modules.lms.seed",
    "aakshara.modules.communications.seed",
    "aakshara.modules.people.seed",
    "aakshara.modules.campus.seed",
    "aakshara.modules.career.seed",
    "aakshara.modules.studios.seed",
    "aakshara.modules.migration.seed",
]


def seed_domain(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for name in SEEDERS:
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if name.startswith(exc.name or "~"):
                continue
            raise
        mod.seed(db, tenants)
