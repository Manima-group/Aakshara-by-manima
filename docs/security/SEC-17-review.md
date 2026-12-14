# SEC-17 code review record

SEC-17 requires code review with **Manima reviewer sign-off** before release. This file records what has been reviewed automatically and what still needs a human reviewer. Claude cannot sign off on its own work.

## Automated review completed

| Check | Result | Where |
|---|---|---|
| Static analysis (ruff incl. bandit rules `S`, bugbear `B`) | Clean; each `noqa` carries a justification | CI `api` job |
| bandit | Clean | CI `security` job |
| Secrets scan (gitleaks, full history) | Clean; allowlist covers synthetic fixtures only (`.gitleaks.toml`) | CI `security` job |
| Dependency audit (pip-audit, npm audit web + mobile) | Clean at 49aecf0 | CI `security` job |
| Container scan (Trivy) | Web image clean. API image: Debian base OS packages only; `OS_UPGRADE=true` in CI builds applies the security updates | CI `security` job |
| IaC scan (Trivy config) | Clean, with two documented ignores (public ALB by design; app egress 443 to providers via NAT until an egress allowlist is set) | CI `security` job |
| Route policy gate | 560 routes, 0 without a policy | `test_sec02_route_policy.py` |

## Human review required (Manima reviewer)

Please review and sign below. Suggested focus areas, by risk:

1. **Money paths:** `modules/finance/` (posting, allocation, refunds, settlement, webhooks, receipts) and `migration.opening_balance`.
2. **Isolation:** `rls.py`, `db.py`, `core/access.py`, `core/scope.py`, the RLS migrations (0001, 0008, 0010) and every SECURITY DEFINER function (`outbox_pending_tenants`, `outbox_dead_summary`, `payment_account_lookup`).
3. **Identity:** sessions, MFA, password reset, platform/tenant separation.
4. **Public surface:** `modules/public`, public forms, verification tokens, file links, webhooks.
5. **AI:** Kokila tool scoping and refusal list.
6. **Infrastructure:** Terraform security groups, IAM task roles, KMS, secrets wiring.

| Reviewer | Scope reviewed | Commit | Decision (approve / changes requested) | Date |
|---|---|---|---|---|
| | | | | |

Until this table has an approving entry, no requirement in `docs/traceability.csv` is `accepted` and the release gate in `docs/known-issues.md` stays closed.
