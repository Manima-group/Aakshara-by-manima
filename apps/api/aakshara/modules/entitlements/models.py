from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base, PlatformModel, utcnow


class FeatureDefinition(Base):
    __tablename__ = "feature_definition"
    __rls__ = "none"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(40))
    edition: Mapped[str] = mapped_column(String(10))
    core: Mapped[bool] = mapped_column(Boolean)
    quota_unit: Mapped[str | None] = mapped_column(String(40))
    provider: Mapped[str | None] = mapped_column(String(40))
    history_protected: Mapped[bool] = mapped_column(Boolean, default=False)
    lifecycle: Mapped[str] = mapped_column(String(20), default="ga")


class FeatureDependency(Base):
    __tablename__ = "feature_dependency"
    __rls__ = "none"
    feature_key: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"), primary_key=True)
    depends_on: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"), primary_key=True)


class Plan(PlatformModel):
    __tablename__ = "plan"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    edition: Mapped[str] = mapped_column(String(10), default="both")


class PlanVersion(PlatformModel):
    __tablename__ = "plan_version"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="active")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    # price is configuration, never hardcoded: amount per billing unit per period
    price_minor: Mapped[int] = mapped_column(default=0)
    billing_unit: Mapped[str] = mapped_column(String(30), default="flat")  # flat|per_student|per_campus
    period: Mapped[str] = mapped_column(String(10), default="annual")
    __table_args__ = (UniqueConstraint("plan_id", "version_no"),)


class PlanFeature(Base):
    __tablename__ = "plan_feature"
    __rls__ = "none"
    plan_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan_version.id"), primary_key=True)
    feature_key: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"), primary_key=True)
    quota: Mapped[int | None]
    addon: Mapped[bool] = mapped_column(Boolean, default=False)


class TenantFeatureOverride(PlatformModel):
    __tablename__ = "tenant_feature_override"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    feature_key: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"))
    mode: Mapped[str] = mapped_column(String(10))  # on|off (inherit = row absent)
    quota: Mapped[int | None]
    effective_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime | None]
    reason: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "feature_key"),)


class CampusFeaturePolicy(PlatformModel):
    """Campus may only narrow tenant grants (mode is always 'off')."""

    __tablename__ = "campus_feature_policy"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    campus_id: Mapped[uuid.UUID]
    feature_key: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"))
    mode: Mapped[str] = mapped_column(String(10), default="off")
    __table_args__ = (UniqueConstraint("tenant_id", "campus_id", "feature_key"),)


class PlatformFeatureBlock(PlatformModel):
    """Global emergency block."""

    __tablename__ = "platform_feature_block"
    feature_key: Mapped[str] = mapped_column(ForeignKey("feature_definition.key"), unique=True)
    reason: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ProviderReadiness(PlatformModel):
    __tablename__ = "provider_readiness"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    provider: Mapped[str] = mapped_column(String(40))
    adapter: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(20), default="not_configured")  # not_configured|sandbox|live|degraded
    secret_ref: Mapped[str | None] = mapped_column(String(200))
    account_ref: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "provider"),)


class FeatureChangeRequest(PlatformModel):
    __tablename__ = "feature_change_request"
    __rls__ = "usage"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), index=True)
    changes: Mapped[list] = mapped_column(JSON)  # [{feature_key, mode, quota}]
    expected_version: Mapped[int]
    impacts: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="previewed")  # previewed|pending_approval|committed|rejected|scheduled
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(Text)
    effective_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    requested_by: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    committed_version: Mapped[int | None]
    origin: Mapped[str] = mapped_column(String(20), default="platform")  # platform|tenant_request


class EntitlementVersion(PlatformModel):
    """Immutable snapshot of a tenant's effective configuration after each committed change."""

    __tablename__ = "entitlement_version"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    version_no: Mapped[int]
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    change_request_id: Mapped[uuid.UUID | None]
    actor_user_id: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "version_no"),)


class UsageCounter(PlatformModel):
    __tablename__ = "usage_counter"
    __rls__ = "usage"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    unit: Mapped[str] = mapped_column(String(40))
    period: Mapped[str] = mapped_column(String(20), default="current")
    used: Mapped[int] = mapped_column(default=0)
    reserved: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "unit", "period"),)


class UsageEvent(PlatformModel):
    __tablename__ = "usage_event"
    __rls__ = "usage"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    unit: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int]
    dedupe_key: Mapped[str] = mapped_column(String(200))
    __table_args__ = (UniqueConstraint("tenant_id", "unit", "dedupe_key"), Index("ix_usage_event_t", "tenant_id", "unit"))


class Subscription(PlatformModel):
    __tablename__ = "subscription"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), index=True)
    plan_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan_version.id"))
    status: Mapped[str] = mapped_column(String(20), default="trial")  # trial|active|grace|paused|suspended|cancelled|archived
    current_period_start: Mapped[datetime]
    current_period_end: Mapped[datetime]
    trial_ends_at: Mapped[datetime | None]
    grace_ends_at: Mapped[datetime | None]
    scheduled_plan_version_id: Mapped[uuid.UUID | None]
    scheduled_change_at: Mapped[datetime | None]
    cancel_at: Mapped[datetime | None]
    quantity: Mapped[int] = mapped_column(default=1)
    notes: Mapped[str | None] = mapped_column(Text)
