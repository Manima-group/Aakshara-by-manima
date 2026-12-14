"""Migration Centre persistence (V4-24, Appendix A pp31-33)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class MigrationProject(TenantModel):
    __tablename__ = "migration_project"
    name: Mapped[str] = mapped_column(String(200))
    source_system: Mapped[str] = mapped_column(String(40))  # legacy_school_erp_csv|college_sheet
    status: Mapped[str] = mapped_column(String(30), default="draft")
    # draft|staged|dry_run_done|approved|executing|executed|reconciled|cut_over|cancelled
    requested_by: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    approved_mapping_version: Mapped[int | None]
    checkpoint: Mapped[dict] = mapped_column(JSON, default=dict)
    inventory: Mapped[dict] = mapped_column(JSON, default=dict)
    quality_score: Mapped[int | None]
    delta_watermark: Mapped[datetime | None]
    cutover_at: Mapped[datetime | None]
    signed_off_by: Mapped[uuid.UUID | None]
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)


class MigrationFile(TenantModel):
    __tablename__ = "migration_file"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_file.id"))
    display_name: Mapped[str] = mapped_column(String(200))
    rows: Mapped[int] = mapped_column(default=0)
    fingerprint: Mapped[str] = mapped_column(String(64))
    batch_label: Mapped[str] = mapped_column(String(30), default="initial")  # initial|delta-N


class MappingVersion(TenantModel):
    __tablename__ = "mapping_version"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    version_no: Mapped[int]
    rules: Mapped[dict] = mapped_column(JSON)
    lookups: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("tenant_id", "project_id", "version_no"),)


class StagingRow(TenantModel):
    __tablename__ = "staging_row"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    migration_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_file.id"))
    row_no: Mapped[int]  # project-wide order (dependency + checkpoint order)
    file_line: Mapped[int] = mapped_column(default=0)  # 1-based line within the source file (error report)
    entity: Mapped[str] = mapped_column(String(30), default="student")  # student|guardian_set
    source_id: Mapped[str | None] = mapped_column(String(80))
    raw: Mapped[dict] = mapped_column(JSON)
    normalized: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|valid|warning|error|duplicate|imported|skipped|conflict
    planned_action: Mapped[str | None] = mapped_column(String(20))  # create|update|skip|conflict
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (Index("ix_staging_row_order", "tenant_id", "project_id", "row_no"),)


class ValidationIssue(TenantModel):
    __tablename__ = "validation_issue"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    staging_row_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staging_row.id"))
    row_no: Mapped[int | None]
    field: Mapped[str | None] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10))  # error|warning
    message: Mapped[str] = mapped_column(Text)


class ImportBatch(TenantModel):
    __tablename__ = "import_batch"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    batch_no: Mapped[int]
    run_label: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))  # committed|failed
    rows: Mapped[int] = mapped_column(default=0)
    first_row_no: Mapped[int]
    last_row_no: Mapped[int]


class SourceIdMap(TenantModel):
    """Durable source-id mapping: tenant + source system + entity + source id -> target (idempotent retries)."""

    __tablename__ = "source_id_map"
    source_system: Mapped[str] = mapped_column(String(40))
    entity: Mapped[str] = mapped_column(String(30))
    source_id: Mapped[str] = mapped_column(String(120))
    target_id: Mapped[uuid.UUID]
    fingerprint: Mapped[str] = mapped_column(String(64))
    target_version: Mapped[int] = mapped_column(default=1)
    project_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "source_system", "entity", "source_id"),)


class ImportLineage(TenantModel):
    """Append-only lineage of every write made by migration."""

    __tablename__ = "import_lineage"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    entity: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[uuid.UUID]
    source_system: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(20))  # created|updated
    batch_no: Mapped[int]


class OpeningBalance(TenantModel):
    __tablename__ = "migration_opening_balance"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    student_id: Mapped[uuid.UUID]
    fee_head_code: Mapped[str] = mapped_column(String(40))
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    source_ref: Mapped[str] = mapped_column(String(120))
    __table_args__ = (UniqueConstraint("tenant_id", "student_id", "fee_head_code", "source_ref"),)


class ReconciliationReport(TenantModel):
    __tablename__ = "reconciliation_report"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("migration_project.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))  # balanced|variance
    data: Mapped[dict] = mapped_column(JSON)
    finance_signed_off_by: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
