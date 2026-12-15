"""Test harness: fresh PostgreSQL database per session, migrations as owner, runtime as aakshara_app."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

import psycopg
import pyotp
import pytest

# Superuser DSN used only to (re)create the throwaway test database and the two roles.
# Put the password in the DSN or in PGPASSWORD, e.g. postgresql://postgres:secret@localhost:5432/postgres.
# `scripts/test-db.sh` starts a disposable PostgreSQL 16 on port 55432 that matches these settings.
ADMIN_DSN = os.environ.get("AAKSHARA_TEST_ADMIN_DSN", "postgresql://postgres@localhost:5432/postgres")
DB = os.environ.get("AAKSHARA_TEST_DB", "aakshara_test")
HOST = os.environ.get("AAKSHARA_TEST_DB_HOST") or (urlsplit(ADMIN_DSN).netloc.rsplit("@", 1)[-1] or "localhost:5432")
OWNER_PW = os.environ.get("AAKSHARA_TEST_OWNER_PASSWORD", "aakshara_owner")
APP_PW = os.environ.get("AAKSHARA_TEST_APP_PASSWORD", "aakshara_app")
os.environ["AAKSHARA_ENV"] = "test"
os.environ["AAKSHARA_DATABASE_URL"] = f"postgresql+psycopg://aakshara_app:{quote(APP_PW)}@{HOST}/{DB}"
os.environ["AAKSHARA_DATABASE_OWNER_URL"] = f"postgresql+psycopg://aakshara_owner:{quote(OWNER_PW)}@{HOST}/{DB}"
os.environ.setdefault("AAKSHARA_STORAGE_LOCAL_DIR", "/tmp/aakshara-test-storage")
API_DIR = Path(__file__).resolve().parents[1]
PASSWORD = "Demo@Aakshara2026"
TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def _admin_connect(dsn):
    try:
        return psycopg.connect(dsn, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as exc:
        pytest.exit(
            f"Cannot reach the test PostgreSQL as superuser ({urlsplit(dsn)._replace(netloc=HOST).geturl()}): {exc}\n"
            "Run scripts/test-db.sh for a disposable test database, or set AAKSHARA_TEST_ADMIN_DSN "
            "(or PGPASSWORD) for your own PostgreSQL 16. See README 'Tests and checks'.",
            returncode=2,
        )


def _ensure_roles(conn):
    """Same roles as infra/db/00-roles.sql (SEC-01: runtime role is NOSUPERUSER/NOBYPASSRLS)."""
    roles = {
        "aakshara_owner": (OWNER_PW, "NOSUPERUSER NOCREATEROLE NOBYPASSRLS"),
        "aakshara_app": (APP_PW, "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT"),
    }
    for name, (pw, attrs) in roles.items():
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone():
            conn.execute(f"CREATE ROLE {name} LOGIN PASSWORD '{pw.replace(chr(39), chr(39) * 2)}' {attrs}")


def _create_db():
    with _admin_connect(ADMIN_DSN) as conn:
        _ensure_roles(conn)
        conn.execute(f'DROP DATABASE IF EXISTS "{DB}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{DB}" OWNER aakshara_owner')
    dsn = ADMIN_DSN.rsplit("/", 1)[0] + f"/{DB}"
    with _admin_connect(dsn) as conn:
        conn.execute("ALTER SCHEMA public OWNER TO aakshara_owner")
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")  # facility booking exclusion constraint


@pytest.fixture(scope="session", autouse=True)
def database():
    _create_db()
    env = dict(os.environ)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, check=True,
                   capture_output=True)
    subprocess.run([sys.executable, "-m", "aakshara.seed"], cwd=API_DIR, env=env, check=True, capture_output=True)
    yield


@pytest.fixture(autouse=True)
def _reset_limits():
    from aakshara.security.ratelimit import reset_memory

    reset_memory()
    yield


@pytest.fixture(scope="session")
def app(database):
    from aakshara.main import create_app

    return create_app()


class Session:
    def __init__(self, client, csrf):
        self.c = client
        self.csrf = csrf

    def _h(self, extra=None):
        h = {"X-CSRF-Token": self.csrf}
        h.update(extra or {})
        return h

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, json=None, headers=None, **kw):
        return self.c.post(url, json=json, headers=self._h(headers), **kw)

    def put(self, url, json=None, headers=None, **kw):
        return self.c.put(url, json=json, headers=self._h(headers), **kw)

    def delete(self, url, headers=None, **kw):
        return self.c.delete(url, headers=self._h(headers), **kw)


@pytest.fixture
def login(app):
    from fastapi.testclient import TestClient

    def _login(email, portal="institution", mfa=True, tenant_slug=None):
        c = TestClient(app)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD, "portal": portal,
                                                "tenant_slug": tenant_slug})
        assert r.status_code == 200, r.text
        s = Session(c, r.json()["csrf_token"])
        if mfa and r.json()["mfa_required"]:
            r2 = s.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(TOTP).now()})
            assert r2.status_code == 200, r2.text
        return s

    return _login


@pytest.fixture
def owner_db():
    from sqlalchemy.orm import Session as S

    from aakshara.db import get_owner_engine

    with S(get_owner_engine()) as db:
        yield db
