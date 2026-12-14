"""Create synthetic load-test users + sessions (bearer tokens) WITHOUT going through login.

Login is rate limited per IP (SEC-04), so a realistic "N concurrent users" test cannot log N users in from one
machine. This harness writes users/memberships/sessions directly with the owner role. It refuses to run in
staging/production. Output: JSON list of {tenant, role, token} on stdout.

  docker compose run --rm --no-deps -v "$PWD/scripts/load:/load:ro" migrate python /load/mint_sessions.py --n 300
Cleanup: same command with --cleanup.
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from aakshara.config import get_settings
from aakshara.core.access import new_token, token_hash
from aakshara.db import get_owner_engine
from aakshara.models_all import Base  # noqa: F401 - registers all models
from aakshara.modules.identity.models import AuthSession, User
from aakshara.modules.tenancy.models import Membership, Tenant

ROLES = ["principal", "accountant", "faculty", "admission_counsellor"]
TENANTS = ["school-a", "school-b", "college-c"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--cleanup", action="store_true")
    a = ap.parse_args()
    if get_settings().is_production_like:
        sys.exit("refusing to create load-test sessions in staging/production")
    with Session(get_owner_engine()) as db:
        ids = list(db.scalars(select(User.id).where(User.email.like("loadtest-%"))))
        if a.cleanup:
            db.execute(delete(AuthSession).where(AuthSession.user_id.in_(ids)))
            db.execute(delete(Membership).where(Membership.user_id.in_(ids)))
            db.execute(delete(User).where(User.id.in_(ids)))
            db.commit()
            print(json.dumps({"removed_users": len(ids)}))
            return
        tenants = {t.slug: t.id for t in db.scalars(select(Tenant).where(Tenant.slug.in_(TENANTS)))}
        out = []
        unusable = "!" + secrets.token_hex(16)  # not a valid argon2 hash: these accounts cannot log in
        for i in range(a.n):
            slug, role = TENANTS[i % 3], ROLES[(i // 3) % len(ROLES)]
            email = f"loadtest-{i:04d}@{slug}.example"
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                u = User(email=email, full_name=f"Load Test {i}", password_hash=unusable, status="active",
                         platform_roles=[], mfa_enabled=False)
                db.add(u)
                db.flush()
            m = db.scalar(select(Membership).where(Membership.user_id == u.id, Membership.tenant_id == tenants[slug]))
            if m is None:
                m = Membership(tenant_id=tenants[slug], user_id=u.id, roles=[role])
                db.add(m)
                db.flush()
            raw = new_token()
            db.add(AuthSession(user_id=u.id, token_hash=token_hash(raw), membership_id=m.id, mfa_verified=True,
                               expires_at=datetime.now(UTC) + timedelta(hours=2), csrf_token=secrets.token_hex(16),
                               user_agent="aakshara-loadtest"))
            out.append({"tenant": slug, "role": role, "token": raw})
        db.commit()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
