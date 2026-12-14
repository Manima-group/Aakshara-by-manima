# Technical design document

This document complements `docs/architecture.md`. It covers how the system is built: the contracts, invariants and the places where they are enforced. Each invariant names the test that proves it. Results are in `docs/test-report.md`.

## 1. Request lifecycle

1. Middleware assigns a request ID, enforces trusted hosts, HTTPS redirect and HSTS when `AAKSHARA_HTTPS_ONLY`, CORS limited to configured origins, and security headers (CSP, frame-ancestors none, nosniff, referrer policy, permissions policy).
2. The route policy dependency resolves the session (cookie plus CSRF, or bearer) and the membership. The tenant comes from the membership, never from client input (SEC-03). It then checks MFA, the feature grant (resolver) and the permission.
3. `db_session` opens a transaction and sets the RLS GUCs with `set_config(..., true)`, which are transaction-local. Pooled connections therefore cannot leak context (`test_context_is_transaction_scoped_on_pooled_connection`, `test_pool_reuse_across_tenants_many_times`).
4. The service performs the domain logic, audit events and outbox writes in the same transaction.
5. Errors map to `{error:{code,message,request_id}}`. Internals are never returned (`test_validation_error_shape_has_no_internals`). Pool exhaustion returns 503 `service_busy` with `Retry-After`.

## 2. Data conventions

- UUID primary keys, `tenant_id` on every tenant-owned table, `created_at`/`created_by` and optimistic `version` where edits are concurrent.
- RLS kinds: `tenant`, `membership`, `config`, `usage`, `audit` (insert/select only), `outbox` (NULL tenant = platform event), `platform_only`. `test_every_tenant_table_has_rls_enabled` enforces coverage.
- Money: `BIGINT` minor units plus `currency`. No floats anywhere in finance.
- History: posted journals, receipts, issued documents, result versions, form/workflow/template versions and audit are append-only. Corrections create new versions or reversals.
- Lists: cursor pagination, allowlisted sort fields (SEC-06), counts capped at 10,000 (`total_capped`), and trigram indexes for student search.

## 3. Entitlements (V4-04, V4-31/32, Appendix A pp24-27)

- Registry: `aakshara/registry/features.py`, 122 stable keys with editions, dependencies (validated as a DAG), quota units, provider readiness and `history_protected`.
- Resolution order: core (always on) → plan grants → tenant override → campus override (can only narrow) → schedule/expiry → dependency closure → edition compatibility → provider readiness (live actions only) → quota.
- Changes are versioned (`config_version`). Stale writes are rejected. Sensitive changes need a second platform approver. Each change records before/after, actor, reason and request ID.
- Disabling a feature blocks new actions and job execution. History-protected features keep read access to past records and obligations such as callbacks, refunds and exports.

## 4. Finance (V4-11/12, Appendix A pp6-9, 18-23)

- Fee templates are versioned. An assessment produces invoices, and concessions follow maker-checker.
- Orders need an `Idempotency-Key`. Provider webhooks are verified on the raw body and stored as `provider_event` (unique per tenant/account/event). Processing happens asynchronously through the outbox.
- Posting transaction: allocation (capped at collectible), balanced journal, receipt with a unique tenant-local number and an immutable snapshot, then the outbox entries for render and delivery. A duplicate or concurrent delivery yields exactly one payment, one posting and one receipt (SEC-19, T-04).
- Refunds are capped at the refundable amount, need a different approver, and post reversal journals. The collectible model is `amount = paid + refunded + concession + collectible`, with net paid = paid − refunded (T-05).
- Settlement import is de-duplicated. Variances go to bank suspense. A period close blocks posting, and reopening needs a second person.
- Flex instalment plans follow the spec example exactly (`test_flex_plan_spec_example`). Credit, lending and mandates are implemented as gated adapters only.

## 5. Outbox and jobs

- `outbox_event(topic, payload, dedupe_key, tenant_id, status, attempts, next_attempt_at, error_class)`.
- Dispatcher: platform context lists tenants with pending events through SECURITY DEFINER `outbox_pending_tenants()`, then processes each tenant under its own RLS context. Backoff is exponential, up to 8 attempts, then `dead`.
- Operations: `GET /api/v1/platform/outbox/dead` (summary only, no payloads) and `POST /api/v1/platform/outbox/{id}/replay` (needs `platform.queue.administer`, a reason, and is audited; returns 409 unless the event is dead).
- Scheduled jobs (Celery beat): outbox dispatch every 10 s, SLA sweeps every 5 min (helpdesk/maintenance/workflow escalation, skipping tenants that are not entitled), and the billing lifecycle hourly (trial → grace → suspended).
- The work inbox turns notification, approval and exception events into role-targeted `work_item` rows, idempotent per (topic, key).

## 6. Studios (V4-20..22)

- Forms and custom fields use a JSON schema with a safe expression language: an AST allowlist with no attributes, calls, subscripts or comprehensions. Submissions pin the schema version and are idempotent.
- Workflows are versioned graphs, validated (reachability, no illegal cycles) and pinned per run. They support delegation with expiry, SLA escalation, and no self-approval. A cancelled run cannot post.
- Automations: event → condition → allowlisted internal action. Arbitrary HTTP is not possible. They de-duplicate, stop on recursion and re-check the feature at execution.
- Reports draw on a catalog of permission-scoped datasets with parameterised filters. Exports neutralise CSV injection. Saved reports are versioned. Websites publish versions and support rollback.

## 7. Migration Centre (V4-24, Appendix A pp31-33)

Flow: project → upload (CSV/XLSX/JSON, plus ZIP with traversal and bomb checks) → profile → mapping (versioned) → dry run → validate → approve → batched import with checkpoints (resumable, cancel at a batch boundary) → reconcile (counts, money) → delta → cutover → compensating rollback. Opening balances post through `migration.opening_balance` and never issue receipts or notifications. Migration mode parks payment events and suppresses messages.

## 8. LMS, Connect and Kokila (V4-10, V4-23)

- Courses are versioned through author/reviewer/publisher roles. Rosters come from sections. Attempts autosave with a version check, and submission is immutable. 30 parallel submissions produce exactly 30 attempts. The answer key is released only after the release time. Grade sync goes through the outbox and is idempotent.
- Connect provides notices (audience plus expiry), bulk sends (different approver, marketing consent), preferences and a delivery pipeline with signed callbacks (sandbox).
- Kokila is disabled by default. It uses scoped read-only tools (the caller's permissions and own-child scope) and refuses actions such as refunds, publishing, messaging, disciplinary steps and medical advice. Retrieved text is treated as data (prompt-injection test). Answers are audited. The real model adapter is a placeholder until a provider is approved.

## 9. Security controls

See `docs/security/controls.md` for the SEC-01..SEC-19 matrix with enforcement points, tests and CI evidence.

## 10. Migrations and compatibility

Alembic revisions 0001–0011. Each one is tested for upgrade → downgrade → upgrade in CI, and `alembic check` reports no drift. Policy: expand/contract. A release only adds nullable or defaulted columns and tables. Destructive changes ship in a later release once no running version reads them. That keeps image rollback safe without a schema downgrade (see `docs/runbooks/rollback.md`).
