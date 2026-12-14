# Runbook: rollback

Policy: **roll back the image, not the schema.** Because every release is expand-only (see `deploy.md`), the previous image runs correctly on the newer schema.

1. Identify the last good image digest from the release record.
2. Update the ECS services to that digest (or let the circuit breaker do it). Compose equivalent: retag `previous`, then `docker compose up -d`.
3. Leave the schema alone. If a migration itself is faulty and not yet used by data, run `alembic downgrade -1` **only** after a backup checkpoint and with approver sign-off.
4. Check that outbox events written by the newer version are still handled. Handlers must tolerate unknown fields. Watch `GET /api/v1/platform/outbox/dead`.
5. Write a postmortem (`incident.md`).

Drill: `scripts/drills/rollback.sh` PASS (`docs/evidence/drill-rollback.log`). This was a mechanism rehearsal with the same image retagged, plus schema 0010→0009→0010. A cross-version rollback on staging is pending.
