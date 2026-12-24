from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, PlatformModel, TenantModel, utcnow


class Tenant(PlatformModel):
    """Institution tenant. edition: school (Pathashala) | college (Kalashala)."""

    __tablename__ = "tenant"
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    edition: Mapped[str] = mapped_column(String(10))  # school | college
    lifecycle: Mapped[str] = mapped_column(String(20), default="trial")  # trial|active|grace|suspended|cancelled|archived
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    demo_expires_at: Mapped[datetime | None]
    timezone: Mapped[str] = mapped_column(String(60), default="Asia/Kolkata")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    config_version: Mapped[int] = mapped_column(default=1)
    group_name: Mapped[str | None] = mapped_column(String(200))
    reseller_id: Mapped[uuid.UUID | None]
    customer_success_owner: Mapped[uuid.UUID | None]
    branding: Mapped[dict] = mapped_column(JSON, default=dict)  # published branding snapshot
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # Migration mode suppresses outbound notifications and live payment callbacks (V4-24)
    migration_mode: Mapped[bool] = mapped_column(Boolean, default=False)


class Campus(TenantModel):
    __tablename__ = "campus"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class Membership(TenantModel):
    """Explicit tenant membership; role and campus scope derive authorisation (SEC-03)."""

    __tablename__ = "membership"
    __rls__ = "membership"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    roles: Mapped[list] = mapped_column(JSON, default=list)
    campus_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty = all campuses of tenant
    status: Mapped[str] = mapped_column(String(20), default="active")
    department_ids: Mapped[list] = mapped_column(JSON, default=list)
    valid_until: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"),)


class BrandingVersion(TenantModel):
    __tablename__ = "branding_version"
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|retired
    theme: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "version_no"),)


class Reseller(PlatformModel):
    __tablename__ = "reseller"
    name: Mapped[str] = mapped_column(String(200))
    commission_bps: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="active")


class SupportAccessGrant(Base):
    """Time-bound, justified, tenant-approved support access (no unrestricted impersonation)."""

    __tablename__ = "support_access_grant"
    __rls__ = "config"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    support_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    reason: Mapped[str] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class RetentionRule(TenantModel):
    """Retention matrix row (V4-34.02). No built-in durations: a domain with no approved rule keeps everything.
    A proposal becomes current only when a different person with tenancy.retention.approve approves it."""

    __tablename__ = "retention_rule"
    domain: Mapped[str] = mapped_column(String(30))
    keep_months: Mapped[int | None]  # None = keep indefinitely
    basis: Mapped[str] = mapped_column(String(1000))  # the policy / legal reference the approver relied on
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed|approved|rejected|superseded
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
