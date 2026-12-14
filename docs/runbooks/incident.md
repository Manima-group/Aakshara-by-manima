# Runbook: security or service incident

Flow (V4-34): **detect → triage → contain → preserve evidence → notify owners/authorities as required → recover → postmortem.**

| Severity | Examples | Response |
|---|---|---|
| SEV1 | Cross-tenant data exposure, payment mis-posting, credential leak | Page the on-call lead and Manima owner immediately. Contain within 1 h |
| SEV2 | Module outage, webhook backlog > 1 h, failed backup | Fix within the business day |
| SEV3 | Single-user defect, cosmetic | Backlog |

- **Contain:** disable the affected feature per tenant from the Control Centre (blocks new actions and keeps history). Revoke sessions (`POST /api/v1/auth/sessions/revoke-all`) and rotate secrets (`secrets.md`). Use migration mode to park payment events if needed.
- **Evidence:** the audit log is append-only. Export it with `platform.audit.export`. Keep request IDs from error reports.
- **Notify:** qualified owners decide whether regulators, guardians or institutions must be notified. Do not assume legal timelines.
- **Support access:** there is no cross-tenant impersonation. Support uses time-bound, tenant-approved access grants (`platform.support.access_grant`).
