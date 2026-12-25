# Runbook: deploy

Applies to staging and production (Terraform in `infra/terraform`). Production deploys need a Manima approver.

1. **Preconditions:** CI green on the commit (ci + security). The release note lists migrations and known issues. A backup checkpoint is confirmed (`backup-restore.md`).
2. **Build:** CI builds immutable images tagged with the commit SHA (`OS_UPGRADE=true`) and pushes them to ECR. Never deploy `latest`.
3. **Migrate:** run the one-off `migrate` ECS task (`alembic upgrade head` as `aakshara_owner`). Migrations must be expand-only (new tables, nullable or defaulted columns). Destructive (contract) changes ship in a later release once no running version reads them. Never auto-run destructive changes (V4-35). The same upgrade writes the feature registry (feature_definition, feature_dependency) from code when it reaches head; no demo seed is needed (D-REG-01).
4. **Roll out:** update the ECS services (api, worker, scheduler, web) to the new image. The deployment circuit breaker rolls back automatically on failed health checks.
5. **Verify:** `/health/ready` is 200, the web smoke test passes (`npx playwright test tests/e2e/public.spec.ts`), there are no `dead` outbox events (`GET /api/v1/platform/outbox/dead`), and the error rate and p95 stay within guardrails for 30 minutes.
6. **Record:** the release record holds the commit, image digests, the migration head (`alembic current`) and known issues.

Local or Compose equivalent: `docker compose up -d --build --wait`. The `migrate` service runs before `api`, `worker` and `scheduler` start.
