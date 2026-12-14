"""Domain seed data (extended per checkpoint). Runs as owner role (RLS not applied to owner)."""
from __future__ import annotations

import importlib
import uuid

from sqlalchemy.orm import Session

SEEDERS = [
    "aakshara.modules.students.seed",
    "aakshara.modules.academics.seed",
    "aakshara.modules.finance.seed",
    "aakshara.modules.lms.seed",
    "aakshara.modules.campus.seed",
    "aakshara.modules.career.seed",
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
