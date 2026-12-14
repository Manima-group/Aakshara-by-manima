# Architecture

Spec references: V4-26 (architecture contract), V4-29 (API conventions), V4-34/35 (security, infrastructure). Decisions are in `docs/decisions.md`.

## System context

```mermaid
flowchart LR
  subgraph Users
    P[Parents / students] ; S[Institution staff] ; M[Manima operators] ; V[Public visitors]
  end
  subgraph Aakshara
    WEB[Next.js web\npublic site, institution app,\nparent portal, Control Centre]
    MOB[Expo mobile app\noffline queue]
    API[FastAPI modular monolith\n/api/v1]
    WRK[Celery worker]
    BEAT[Celery beat]
    PG[(PostgreSQL 16\nRLS per tenant)]
    RD[(Redis\nbroker + rate limits)]
    OBJ[(Private object storage\nlocal volume / S3)]
  end
  subgraph Providers [External providers: gated, sandbox until Manima approval]
    PAY[Payment gateway]; MSG[WhatsApp / SMS / email]; AI[Kokila model service]; OTH[GPS, biometric, OCR, e-sign, govt]
  end
  V --> WEB; P --> WEB; P --> MOB; S --> WEB; S --> MOB; M --> WEB
  WEB -- same-origin /api rewrite --> API
  MOB -- bearer token --> API
  API --> PG; API --> RD; API --> OBJ
  WRK --> PG; WRK --> OBJ; BEAT --> RD; WRK --> RD
  API -. adapters .-> PAY; WRK -. adapters .-> MSG; API -. adapters .-> AI; API -. adapters .-> OTH
  PAY -- signed webhooks --> API
```

## Runtime boundaries

| Concern | Design |
|---|---|
| Tenancy | Every tenant-owned row has `tenant_id`. PostgreSQL RLS policies read transaction-local GUCs (`app.tenant_id`, `app.user_id`, `app.platform`, `app.campus_ids`) set by the request/job session. The runtime role `aakshara_app` is NOSUPERUSER/NOBYPASSRLS. Migrations run as `aakshara_owner`. |
| Authorisation | Every route declares a policy: `access(feature, permission)`, `platform_access(perm)`, `authenticated()`, `public(reason)` or `webhook(provider)`. `create_app()` refuses to start if any route lacks one (SEC-02). Contextual predicates (own child, assigned section, campus) live in services. |
| Entitlements | One resolver computes effective grants from plan → tenant override → campus override → schedule/expiry → dependencies → provider readiness → quota. It is cached by `(tenant, config_version, campus, lifecycle)` and re-checked by jobs at execution time. |
| Money | Integer minor units plus currency. Posted journal lines are append-only with reversal records. Receipts are issued once per verified collection inside the posting transaction. Rendering and delivery go through the outbox, so a delivery failure can never roll back a payment. |
| Async | Transactional outbox (`outbox_event`) written in the same transaction as the business change. The Celery beat dispatcher drains it per tenant under RLS, with exponential backoff (8 attempts), a dead-letter state, platform replay (audited) and idempotent handlers keyed by dedupe key. |
| Files | Private storage only. Downloads use short-lived HMAC-signed links. Uploads are checked for type sniffing, size, archive expansion and malware (sandbox scanner, or ClamAV profile). |
| Sessions | Server-side sessions: HttpOnly Secure SameSite cookie plus CSRF token for web; bearer tokens for mobile. MFA (TOTP) is required for privileged tenant roles and all platform roles. |
| Rate limits | Redis fixed-window limits per IP/account/route. If Redis is unavailable the limiter falls back to an in-process limiter, so limits still apply. |
| Observability | Request IDs on every response and error, structured logs, and redacted audit events. Metrics and alerts are defined for staging in Terraform outputs and runbooks. |

## Code layout (API)

`apps/api/aakshara/`
- `core/`: access policies, sessions, errors, pagination, outbox, files, audit, scope helpers
- `registry/`: feature registry (122 keys) and permission registry (domain.resource.action)
- `modules/<domain>/`: `models.py`, `service.py`, `routes.py` and optional `handlers.py`, one per domain: identity, tenancy, entitlements, billing, platform, students, admissions, academics, exams, lms, finance, documents, people, campus, career, communications, ai, studios, migration, inbox, public
- `workers/`: Celery app, scheduled jobs and outbox handlers
- `alembic/versions/`: 0001–0011 (expand/contract policy; see `docs/runbooks/deploy.md`)

Cross-domain calls go through service functions or outbox topics (`docs/contracts/outbox-topics.md`). A guard test fails if any emitted topic has no consumer.

## Web (Next.js)

- `/`, `/pathashala`, `/kalashala`, `/apply/[slug]` and `/verify/[token]` are public.
- `/login` is the shared sign-in for tenant and platform users, with MFA.
- `/app/*` is the institution app. Navigation is built from `/api/v1/me/capabilities` (features ∧ permissions). Deep links to modules that are not entitled are denied by the API, not only hidden.
- `/parent` is the guardian portal (linked children only).
- `/platform/*` is the Manima Control Centre.
- The design system in `src/design` uses the V4-02 tokens (white `#FFFFFF`, pale blue `#F3F7FF`, navy `#10234B`, royal blue `#2154D8`, yellow `#FFD45A`), Inter and Source Serif 4, and accessible components (axe-checked in CI).

## Deployment (proposed, `infra/terraform`)

AWS ap-south-1 (assumption; see decisions). VPC with private subnets, ALB (HTTPS only), ECS Fargate services (api, worker, scheduler, web) with deployment circuit-breaker rollback, a one-off migrate task, RDS PostgreSQL 16 (encrypted, PITR), ElastiCache Redis (TLS), a private S3 bucket (KMS, versioning, public access blocked), Secrets Manager, ECR and CloudWatch. Staging and production use separate accounts and state (`envs/*.tfvars`).
