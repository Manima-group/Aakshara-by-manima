"""Write the code registry of features and their dependencies into feature_definition / feature_dependency.

Runs at the end of every `alembic upgrade head` (alembic/env.py), so every deployment, not only the demo seed,
has the registry rows that tenant overrides, campus policies and plans refer to (V4-31.01.01). Keys are immutable:
a key is added or updated here, never renamed."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..modules.entitlements.models import FeatureDefinition, FeatureDependency
from .features import FEATURES, validate_registry


def sync_registry(db: Session) -> int:
    validate_registry()  # unique keys, known dependencies, no cycles
    existing = {f.key for f in db.scalars(select(FeatureDefinition))}
    for f in FEATURES:
        fd = db.get(FeatureDefinition, f.key) if f.key in existing else None
        if fd is None:
            fd = FeatureDefinition(key=f.key)
            db.add(fd)
        fd.name, fd.domain, fd.edition, fd.core = f.name, f.domain, f.edition, f.core
        fd.quota_unit, fd.provider, fd.history_protected = f.quota_unit, f.provider, f.history_protected
    db.flush()
    db.execute(delete(FeatureDependency))
    for f in FEATURES:
        for d in f.depends:
            db.add(FeatureDependency(feature_key=f.key, depends_on=d))
    db.flush()
    return len(FEATURES)
