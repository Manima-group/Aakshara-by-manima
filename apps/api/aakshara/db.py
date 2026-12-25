"""Database engine, declarative base and transaction-scoped tenant context (SEC-01).

Every request/job transaction sets PostgreSQL GUCs with set_config(..., is_local=true) so the
values disappear at COMMIT/ROLLBACK and can never leak to the next user of a pooled connection.
RLS policies read these GUCs; when unset they evaluate to NULL and match no rows (fail closed).
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import BigInteger, DateTime, MetaData, String, create_engine, event, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import get_settings

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {uuid.UUID: UUID(as_uuid=True), datetime: DateTime(timezone=True), int: BigInteger}


class PlatformModel(Base):
    """Platform (control-plane) tables. Not tenant owned; protected by API authorization."""

    __abstract__ = True
    __rls__ = "none"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class TenantModel(Base):
    """Tenant-owned table. Gets tenant_id + FORCE ROW LEVEL SECURITY policy in migrations."""

    __abstract__ = True
    __rls__ = "tenant"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        index=True, server_default=text("nullif(current_setting('app.tenant_id', true), '')::uuid")
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[uuid.UUID | None] = mapped_column(default=None)


class VersionedMixin:
    version: Mapped[int] = mapped_column(default=1)


def short_str(n: int = 120):
    return String(n)


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    eng = create_engine(s.database_url, pool_pre_ping=True, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow,
                        pool_timeout=s.db_pool_timeout_s)

    @event.listens_for(eng, "checkout")
    def _reset_on_checkout(dbapi_conn, conn_record, conn_proxy):  # pragma: no cover - defensive
        # Belt and braces: GUCs are transaction-local, but reset session-level values anyway.
        cur = dbapi_conn.cursor()
        cur.execute("RESET app.tenant_id; RESET app.user_id; RESET app.platform; RESET app.campus_ids")
        cur.close()
        dbapi_conn.commit()

    return eng


@lru_cache
def get_owner_engine() -> Engine:
    return create_engine(get_settings().database_owner_url, pool_pre_ping=True)


@event.listens_for(Session, "do_orm_execute")
def _locked_reads_refresh(state) -> None:
    """A row read FOR UPDATE must reflect the locked database row, not an older copy already in the session.

    Without this, a handler that loaded a row, then re-read it with a lock, kept the stale attributes (version,
    status) after waiting on a concurrent writer, so two approvers could both approve (D-LOCK-01)."""
    if state.is_select and getattr(state.statement, "_for_update_arg", None) is not None:
        state.update_execution_options(populate_existing=True)


@lru_cache
def _sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=True)


def apply_context(
    db: Session,
    *,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    platform: bool = False,
    campus_ids: list[uuid.UUID] | None = None,
) -> None:
    """Set transaction-local RLS context. Must be called inside the transaction it protects."""
    db.execute(
        text(
            "SELECT set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true),"
            " set_config('app.platform', :p, true), set_config('app.campus_ids', :c, true)"
        ),
        {
            "t": str(tenant_id) if tenant_id else "",
            "u": str(user_id) if user_id else "",
            "p": "on" if platform else "",
            "c": ",".join(str(c) for c in campus_ids or []),
        },
    )
    db.info["tenant_id"] = tenant_id
    db.info["user_id"] = user_id
    db.info["platform"] = platform
    db.info["campus_ids"] = list(campus_ids or [])


@contextmanager
def scoped_session(
    *,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    platform: bool = False,
    campus_ids: list[uuid.UUID] | None = None,
) -> Iterator[Session]:
    """Open a session whose single transaction carries the given RLS context."""
    db = _sessionmaker()()
    try:
        db.begin()
        apply_context(db, tenant_id=tenant_id, user_id=user_id, platform=platform, campus_ids=campus_ids)

        @event.listens_for(db, "after_begin")
        def _reapply(session, transaction, connection):
            # A commit inside a unit of work starts a new transaction, and SAVEPOINTs fire this hook too.
            # Re-apply the session's CURRENT context (apply_context/as_tenant may have changed it), not the
            # context the session was opened with: otherwise begin_nested() silently drops a platform scope.
            info = session.info
            connection.execute(
                text(
                    "SELECT set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true),"
                    " set_config('app.platform', :p, true), set_config('app.campus_ids', :c, true)"
                ),
                {
                    "t": str(info["tenant_id"]) if info.get("tenant_id") else "",
                    "u": str(info["user_id"]) if info.get("user_id") else "",
                    "p": "on" if info.get("platform") else "",
                    "c": ",".join(str(c) for c in info.get("campus_ids") or []),
                },
            )

        yield db
        if db.in_transaction():
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


Money = BigInteger  # integer minor units only; never float
