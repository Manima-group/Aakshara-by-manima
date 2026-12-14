# Manima Control Centre: operator guide

**Sign in:** open `/login`, choose **Manima Control Centre**, and enter your password and authenticator code. MFA is mandatory for every platform role.

## Tenants and plans
- **Tenants** lists each institution with its edition, plan and lifecycle (trial → active → grace → suspended → archived). Open a tenant to see campuses, branding, entitlements, billing and audit.
- **Plans** are configured here. No prices are hardcoded. A plan grants features, never role permissions.

## Feature entitlements
1. Open a tenant, then the **Entitlements** tab.
2. Change a feature (inherit, on or off, optionally scheduled or with an expiry). Dependencies and edition compatibility are checked. For example, GPS needs Transport, and college-only features are blocked for schools unless explicitly allowed.
3. **Preview** shows what changes for users and jobs. Sensitive changes need a **different approver** (Approvals queue).
4. Disabling a feature blocks new actions immediately, including direct API calls and background jobs. History and obligations remain: refunds, callbacks and exports. Re-enabling restores existing data.

## Billing, support, audit
- **Billing:** SaaS invoices from Manima are separate from school fee receipts. Lifecycle jobs run hourly.
- **Support:** there is no impersonation. Request time-bound access that the tenant approves.
- **Queue health:** there is no screen yet. Use the API (`GET /api/v1/platform/outbox/dead`, then `POST /api/v1/platform/outbox/{id}/replay` with a reason). Payloads are never shown, replay is audited, and each event's effect happens once. See `docs/runbooks/queue-recovery.md`.
- **Audit:** every change records actor, reason, before/after and request ID.
