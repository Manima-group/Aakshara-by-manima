"""Aakshara Studio persistence: forms, custom fields, workflows, automation, reports, dashboards, website."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel

# ---------------- Form Studio (V4-20) ----------------


class FormDefinition(TenantModel):
    __tablename__ = "form_definition"
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(30))  # admission|survey|leave|feedback|complaint|event|internship|general
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    action: Mapped[dict] = mapped_column(JSON, default=dict)  # {"type": "none"|"start_workflow", "workflow_key": ...}
    status: Mapped[str] = mapped_column(String(20), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)


class FormVersion(TenantModel):
    __tablename__ = "form_version"
    form_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("form_definition.id"), index=True)
    version_no: Mapped[int]
    schema: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|paused|retired
    published_by: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "form_id", "version_no"),
                      Index("uq_form_version_published", "tenant_id", "form_id", unique=True,
                            postgresql_where=text("status IN ('published','paused')")))


class FormSubmission(TenantModel):
    __tablename__ = "form_submission"
    form_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("form_definition.id"), index=True)
    form_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("form_version.id"))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    data: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted|in_review|accepted|rejected|closed
    submitted_by: Mapped[uuid.UUID | None]
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    domain_record_type: Mapped[str | None] = mapped_column(String(40))
    domain_record_id: Mapped[uuid.UUID | None]
    language: Mapped[str] = mapped_column(String(10), default="en")
    __table_args__ = (UniqueConstraint("tenant_id", "form_id", "idempotency_key"),)


# ---------------- Custom Fields Studio ----------------


class CustomFieldDefinition(TenantModel):
    __tablename__ = "custom_field_definition"
    entity: Mapped[str] = mapped_column(String(30))  # student|guardian|employee|application|asset
    key: Mapped[str] = mapped_column(String(60))
    label: Mapped[dict] = mapped_column(JSON)  # {"en": "...", "te": "..."}
    field_type: Mapped[str] = mapped_column(String(20))
    options: Mapped[list] = mapped_column(JSON, default=list)
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    sensitivity: Mapped[str] = mapped_column(String(20), default="normal")  # normal|restricted
    searchable: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|deprecated
    version: Mapped[int] = mapped_column(default=1)
    pending_change: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "entity", "key"),)


# ---------------- Workflow Studio (V4-21) ----------------


class WorkflowDefinition(TenantModel):
    __tablename__ = "workflow_definition"
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(40), default="general")
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)


class WorkflowVersion(TenantModel):
    __tablename__ = "workflow_version"
    definition_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_definition.id"), index=True)
    version_no: Mapped[int]
    graph: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|review|published|retired
    reviewed_by: Mapped[uuid.UUID | None]
    published_by: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "definition_id", "version_no"),
                      Index("uq_workflow_version_published", "tenant_id", "definition_id", unique=True,
                            postgresql_where=text("status = 'published'")))


class WorkflowInstance(TenantModel):
    __tablename__ = "workflow_instance"
    definition_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_definition.id"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_version.id"))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|approved|rejected|cancelled|failed
    current_nodes: Mapped[list] = mapped_column(JSON, default=list)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    subject_type: Mapped[str | None] = mapped_column(String(40))
    subject_id: Mapped[uuid.UUID | None]
    started_by: Mapped[uuid.UUID | None]
    outcome: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(default=1)


class WorkflowTask(TenantModel):
    __tablename__ = "workflow_task"
    instance_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_instance.id"), index=True)
    node_id: Mapped[str] = mapped_column(String(60))
    assignee_role: Mapped[str | None] = mapped_column(String(40))
    assignee_user_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|approved|rejected|cancelled|escalated|skipped
    due_at: Mapped[datetime | None]
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    comment: Mapped[str | None] = mapped_column(Text)


class WorkflowTransitionEvent(TenantModel):
    """Append-only audit of every transition/decision."""

    __tablename__ = "workflow_transition_event"
    instance_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_instance.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    node_id: Mapped[str | None] = mapped_column(String(60))
    actor_user_id: Mapped[uuid.UUID | None]
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class WorkflowDelegation(TenantModel):
    __tablename__ = "workflow_delegation"
    from_user_id: Mapped[uuid.UUID]
    to_user_id: Mapped[uuid.UUID]
    valid_until: Mapped[datetime]
    reason: Mapped[str] = mapped_column(Text)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------- Automation Studio ----------------


class AutomationRule(TenantModel):
    __tablename__ = "automation_rule"
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    trigger_topic: Mapped[str] = mapped_column(String(120), index=True)
    condition: Mapped[str | None] = mapped_column(String(500))
    actions: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|retired
    emergency_stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    bulk: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[uuid.UUID | None]
    max_runs_per_hour: Mapped[int] = mapped_column(default=500)
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)


class AutomationRun(TenantModel):
    __tablename__ = "automation_run"
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("automation_rule.id"), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30))  # executed|skipped_condition|suppressed_migration|recursion_capped|stopped|feature_disabled
    depth: Mapped[int] = mapped_column(default=0)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("tenant_id", "rule_id", "dedupe_key"),)


# ---------------- Report & Dashboard Studio (V4-22) ----------------


class ReportDefinition(TenantModel):
    __tablename__ = "report_definition"
    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    dataset: Mapped[str] = mapped_column(String(60))
    current_version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)


class ReportVersion(TenantModel):
    __tablename__ = "report_version"
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("report_definition.id"), index=True)
    version_no: Mapped[int]
    spec: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "report_id", "version_no"),)


class ReportSchedule(TenantModel):
    __tablename__ = "report_schedule"
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("report_definition.id"))
    frequency: Mapped[str] = mapped_column(String(20))  # daily|weekly|monthly
    recipient_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None]


class ReportExport(TenantModel):
    __tablename__ = "report_export"
    report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("report_definition.id"))
    schedule_id: Mapped[uuid.UUID | None]
    recipient_user_id: Mapped[uuid.UUID]
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    status: Mapped[str] = mapped_column(String(20))  # ready|denied|failed
    row_count: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    filter_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class DashboardLayout(TenantModel):
    __tablename__ = "dashboard_layout"
    role: Mapped[str] = mapped_column(String(40))
    version_no: Mapped[int]
    widgets: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|retired
    __table_args__ = (UniqueConstraint("tenant_id", "role", "version_no"),)


# ---------------- Website Studio ----------------


class SitePage(TenantModel):
    """Draft working copy of a page (controlled blocks only)."""

    __tablename__ = "site_page"
    path: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(200))
    seo_description: Mapped[str | None] = mapped_column(String(300))
    blocks: Mapped[list] = mapped_column(JSON, default=list)
    nav_order: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "path"),)


class SiteVersion(TenantModel):
    """Immutable published snapshot; exactly one is live. Rollback re-points to an earlier version."""

    __tablename__ = "site_version"
    version_no: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(JSON)
    is_live: Mapped[bool] = mapped_column(Boolean, default=False)
    published_by: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "version_no"),
                      Index("uq_site_version_live", "tenant_id", unique=True, postgresql_where=text("is_live")))
