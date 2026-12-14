# Infrastructure (Terraform, AWS)

Reference deployment for staging/production. **Not applied by this repository's CI**; the security workflow runs a
Trivy misconfiguration scan over it.

* Region defaults to `ap-south-1` (Mumbai) for Indian data residency — a reversible assumption recorded in
  `docs/decisions.md`; change `region` if Manima selects another provider/region.
* The VPC/subnets are inputs (owned by the platform/network team).
* Data tier: KMS-encrypted PostgreSQL 16 (TLS forced, PITR backups, deletion protection), Redis with TLS + auth,
  private S3 bucket (public access blocked, SSE-KMS, versioning, TLS-only policy, export/quarantine expiry).
* Compute: ECS Fargate services `web`, `api`, `worker`, `scheduler` plus a one-off `migrate` task; deploys use the
  ECS circuit breaker with automatic rollback.
* Secrets live in AWS Secrets Manager (`aakshara/<env>/*`). Terraform creates the containers; operators set the
  values. No secret values are stored in this repository or in Terraform variables.

```bash
terraform init -backend-config=envs/staging.backend.hcl
terraform plan -var-file=envs/staging.tfvars -var image_tag=$(git rev-parse --short HEAD)
```

After the first apply, create the database roles once with `infra/db/00-roles.sql` (as the RDS admin user), then
store the `aakshara_app` / `aakshara_owner` connection URLs in Secrets Manager.
