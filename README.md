# Aakshara by Manima

One multi-tenant education SaaS with two editions on one shared release:

- **Aakshara Pathashala by Manima — School Management System**
- **Aakshara Kalashala by Manima — College Management System**

Manima operates the platform through the **Manima Control Centre**: tenants, plans, feature entitlements, SaaS billing, migration, support and audit. All data in this repository is synthetic.

> Status: development branch `develop/aakshara-v4`. Not production-ready until the release criteria in `docs/known-issues.md` are cleared and Manima signs off (SEC-17). Live student data, payments and external messaging stay disabled until Manima approves them.

## Repository layout

| Path | What |
|---|---|
| `apps/api` | FastAPI modular monolith (Python 3.13, SQLAlchemy 2, Alembic), Celery worker/beat, tests |
| `apps/web` | Next.js app: public site, institution app, parent portal, Control Centre, design system |
| `apps/mobile` | Expo / React Native role app (staff, parent, student) with offline queue |
| `infra/compose`, `infra/db` | Compose helpers, Postgres role bootstrap (runtime role is NOBYPASSRLS) |
| `infra/terraform` | AWS IaC (ap-south-1 assumption): VPC/ALB, ECS Fargate, RDS, ElastiCache, S3, KMS, Secrets Manager |
| `scripts/drills` | Backup/restore, queue-failure and rollback drills (logs in `docs/evidence`) |
| `scripts/load` | Load harness (per-user minted sessions; refuses production) |
| `scripts/traceability`, `scripts/docs` | Requirement extraction, traceability matrix, generated reference docs |
| `docs/` | SRS, TDD, architecture, runbooks, training, test report, traceability, security review |

## Quick start (Docker Compose)

Requires Docker 24+ with Compose v2.

```bash
cp .env.example .env          # then replace every change-me value (local only; never commit .env)
docker compose up -d --build --wait
```

Services: `postgres`, `redis`, `migrate` (Alembic upgrade + demo seed when `SEED_DEMO=true`), `api` (:8000), `worker` (Celery), `scheduler` (Celery beat), `web` (:3000). Optional profiles: `--profile s3` (MinIO private bucket) and `--profile scan` (ClamAV).

- Web: http://localhost:3000. The home page offers the School / College choice.
- API: http://localhost:8000/api/v1. OpenAPI is in `docs/openapi/openapi.json`. Interactive docs are disabled in production.
- Health: `/health/live`, `/health/ready`.

Database role passwords are applied only when the Postgres volume is first created. If you change `OWNER_DB_PASSWORD` or `APP_DB_PASSWORD` later, or reuse a volume from another checkout, `migrate` fails with `password authentication failed`. To fix it, run `docker compose down -v`, which **deletes local data**, or start under another project name with `docker compose -p <name> up …`.

Behind a TLS-inspecting proxy, set `EXTRA_CA_FILE` and, if needed, `BUILD_NETWORK=host` (see `.env.example`).

## Demo accounts (synthetic, development only)

Password for every demo account: `Demo@Aakshara2026`. Privileged roles need TOTP MFA. The demo TOTP secret is `JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP` (load it into any authenticator app). Change all of these before any shared deployment.

| Tenant | Edition | Plan | Notes |
|---|---|---|---|
| `school-a` Sri Vidya School A | School | pathashala-growth | admissions, attendance, fees, receipts, transport, LMS |
| `school-b` Green Valley School B | School | pathashala-starter | students, attendance, fees, receipts only (no transport, no admissions) |
| `college-c` Godavari College C | College | kalashala-pro | departments, credits, exams, LMS, hostel, placements, finance |

Institution users are `<role>@<tenant>.example`, for example `owner@school-a.example`. Roles include owner, principal, accounts, cashier, teacher, exams, admissions, transport, hr, payroll, library, hostel, placements, gate, clinic, auditor, migration, studio, hod and lms. Guardians are `parent@<tenant>.example` and `parent2@<tenant>.example`.

Manima Control Centre users: `owner@manima.example`, `operator@`, `approver@`, `billing@`, `support@` and `auditor@manima.example`.

## Local development without Docker

```bash
# Run from the repository root. API (needs PostgreSQL 16 + Redis running locally):
(cd apps/api && uv sync && uv run alembic upgrade head && uv run python -m aakshara.seed)
(cd apps/api && uv run uvicorn aakshara.main:app --reload)                         # terminal 1
(cd apps/api && uv run celery -A aakshara.workers.celery_app worker -B)            # terminal 2: outbox, SLA sweeps, billing

# Web (terminal 3)
(cd apps/web && npm ci && API_ORIGIN=http://localhost:8000 npm run dev)
```

## Tests and checks

Run every block **from the repository root**. Each command enters its own directory in a subshell, so you can paste the blocks one after another.

**1. API tests (real PostgreSQL 16 with RLS).** The suite creates a throwaway `aakshara_test` database and the `aakshara_owner` / `aakshara_app` roles itself, so it needs a PostgreSQL superuser login. Pick one option.

Option A, disposable database in Docker (recommended, nothing to configure):

```bash
eval "$(scripts/test-db.sh)"          # starts postgres:16 on 127.0.0.1:55432 and exports AAKSHARA_TEST_ADMIN_DSN
(cd apps/api && uv sync && uv run pytest)
scripts/test-db.sh stop               # when you are done
```

Option B, your own local PostgreSQL 16 (replace `YOUR_PASSWORD`):

```bash
export AAKSHARA_TEST_ADMIN_DSN='postgresql://postgres:YOUR_PASSWORD@localhost:5432/postgres'
(cd apps/api && uv sync && uv run pytest)
```

The test database is dropped and recreated on every run. Never point `AAKSHARA_TEST_ADMIN_DSN` at a server that holds real data. If `aakshara_owner` / `aakshara_app` already exist on that server with other passwords, set `AAKSHARA_TEST_OWNER_PASSWORD` and `AAKSHARA_TEST_APP_PASSWORD`.

**2. API lint and OpenAPI drift:**

```bash
(cd apps/api && uv run ruff check . && uv run python scripts/export_openapi.py --check)
```

**3. Web typecheck and lint:**

```bash
(cd apps/web && npm ci && npm run typecheck && npm run lint)
```

**4. Web end-to-end tests (Playwright + axe).** These need the full stack running with demo data (`docker compose up -d --build --wait`, see above) and a Chromium for Playwright:

```bash
(cd apps/web && npx playwright install chromium && WEB_ORIGIN=http://localhost:3000 npx playwright test)
```

**5. Generated reference docs are up to date:**

```bash
uv run --project apps/api python scripts/docs/generate.py --check
```

**6. Rebuild the traceability matrix from fresh test results** (optional). This writes junit files to `test-results/` and then updates `docs/traceability.csv` and `docs/traceability-summary.md`:

```bash
(cd apps/api && uv run pytest --junitxml=../../test-results/api.xml)
(cd apps/web && WEB_ORIGIN=http://localhost:3000 PLAYWRIGHT_JUNIT_OUTPUT_NAME=../../test-results/web.xml npx playwright test --reporter=list,junit)
uv run --project apps/api python scripts/traceability/build.py --junit test-results/api.xml --junit test-results/web.xml
```

To rebuild it from the committed evidence instead, use `--junit docs/evidence/junit-api.xml --junit docs/evidence/junit-web.xml`.

CI (`.github/workflows/ci.yml`, `security.yml`) runs lint, typecheck, the migration round trip, the route-policy gate (SEC-02), the full pytest suite, OpenAPI drift, web/mobile builds, Playwright with axe, a Compose smoke test, terraform fmt/validate, and pip-audit, npm audit, bandit, gitleaks, Trivy and an SBOM.

## Key documents

- Requirements: `docs/SRS.md`, `docs/requirements/spec_catalog.csv`, traceability in `docs/traceability.csv` (summary: `docs/traceability-summary.md`)
- Design: `docs/architecture.md`, `docs/TDD.md`, `docs/reference/erd.md`
- Generated references: `docs/reference/` (features, permissions, routes, screens)
- Evidence: `docs/test-report.md`, `docs/evidence/`
- User manual with screenshots: `docs/manual/Aakshara-User-Manual.pdf`
- Operations: `docs/runbooks/`. Training: `docs/training/`
- Security: `docs/security/controls.md`, `docs/security/SEC-17-review.md`
- Decisions and gaps: `docs/decisions.md`, `docs/integrations.md`, `docs/known-issues.md`
