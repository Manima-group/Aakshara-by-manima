# Runbook: backup and restore

**Targets (proposed, V4-35):** RPO ≤ 15 min and RTO ≤ 4 h for the core DB. Both are subject to a tested restore on staging, which is not done yet.

## Managed (AWS)
- RDS automated backups with PITR (Terraform `backup_retention_period`), encrypted with KMS. S3 private bucket versioning is on.
- Backup access is separated from application roles (Terraform IAM).
- **Tenant-specific restore** (V4-35): restore the snapshot into an isolated staging instance, extract the tenant's rows under its RLS context, then validate lineage and reconcile money (journals, receipts, receivables). Merge or compensate under change control. **Never overwrite other tenants.**

## Drill (local/Compose): `scripts/drills/backup_restore.sh`
1. `pg_dump -Fc` of the app DB, role definitions without passwords, and a storage volume archive.
2. Restore into a fresh database, then compare every table's row count with the source and check alembic heads.
3. Prove that RLS isolation still holds in the restored copy as the runtime role.

Last run: PASS. 272 tables matched row for row, and isolation held (`docs/evidence/drill-backup-restore.log`).
