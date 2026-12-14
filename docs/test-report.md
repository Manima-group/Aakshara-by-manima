# Test report

Evidence was produced on 2026-12-14 in the development sandbox (4 vCPU, shared). Raw results are committed in `docs/evidence/` (`junit-api.xml`, `junit-web.xml`, drill logs, load JSON). CI evidence comes from GitHub Actions on `develop/aakshara-v4`.

## Summary

| Suite | Command | Result |
|---|---|---|
| API: unit, integration and security (real PostgreSQL 16 with RLS, runtime role NOBYPASSRLS) | `cd apps/api && uv run pytest --junitxml=…` | **185 passed**, 0 failed, 0 skipped |
| API lint (ruff incl. bandit/bugbear rules) | `uv run ruff check .` | Clean |
| OpenAPI drift | `uv run python scripts/export_openapi.py --check` | Up to date |
| Migrations | CI: upgrade → downgrade → upgrade; `alembic check` | No drift (0001–0011) |
| Web typecheck and lint | `npx tsc --noEmit && npx eslint .` | Clean |
| Web e2e (Playwright + axe) against the Compose stack | `npx playwright test` | **13 passed**; 7 screenshot jobs skipped (opt-in `SCREENSHOTS=1`, run separately: 8 passed) |
| Workspace column contract (UI columns ⊆ API fields) | `python scripts/qa/check_workspace_columns.py --tenant <t>` | Pass for school-a, school-b, college-c (lists without seeded rows are not checked) |
| Mobile | `npx tsc --noEmit`, `npm audit` | Clean |
| Generated docs drift | `scripts/docs/generate.py --check` | Up to date |
| CI `ci` and `security` workflows | GitHub Actions | All jobs green at `fce7ff7` (ci 49393560453, security 49393560352) |
| Fresh checkout (README steps, clean clone) | see `docs/evidence/fresh-checkout.md` | Compose healthy; e2e 13 passed; API 185 passed |

## Acceptance T-01..T-12 (V4-36)

Each row lists the automated tests mapped in `scripts/traceability/rules.py`, which were checked against the test bodies. Status comes from the junit files above.

| ID | Scenario | Evidence | Result |
|---|---|---|---|
| T-01 | Two schools + college: different grants, denied direct API, no cross-tenant record | SEC-01 suite (9), cross-tenant 404, edition compatibility, School B admissions/transport denied, browser nav and deep-link denial | Pass |
| T-02 | Entitlement disabled with pending payment | `test_t02_disable_pay_blocks_new_orders_keeps_callbacks_and_refunds` | Pass |
| T-03 | Concurrent seat/bed/library reservation | Last seat, bed allocation and library copy concurrency tests | Pass |
| T-04 | Payment replay: one payment, one posting, one receipt | Duplicate/concurrent webhook deliveries, invalid signature writes nothing, idempotent orders | Pass |
| T-05 | Partial refund / settlement lag | `test_t05_partial_refund_before_settlement_balances_and_single_receipt`, settlement de-duplication and variance | Pass |
| T-06 | Two template versions; secure delivery retry and print | Old receipt unchanged, reprint marked copy, delivery failure never touches payment | Pass (sandbox delivery) |
| T-07 | LMS autosave and grade sync | Learner journey (school + college), autosave conflict, 30 parallel submissions, idempotent grade sync | Pass |
| T-08 | Migration retry/delta | Full CSV lifecycle with interrupt, delta and cutover; notification suppression; parked payment events | Pass |
| T-09 | Workflow rule and approval | Version pinned, feature disabled mid-run, rejection concurrency, no self-approval (procurement, expenses) | Pass |
| T-10 | Rollover and fiscal close | Rollover preview/rerun, period close and second-person reopen, locked year | Pass |
| T-11 | Unauthorized report/file/AI lookup | Report scope and injection, signed-link tamper and expiry, Kokila scoping and own-child, safe error shape | Pass |
| T-12 | Backup restore, queue failure, provider outage, rollback | Dead-letter and single replay, Redis-outage rate-limit fallback, provider gates, plus the drills below | Pass, with caveats (below) |

## Drills (T-12)

| Drill | Script | Result |
|---|---|---|
| Backup and restore | `scripts/drills/backup_restore.sh` | PASS. 272 tables match row for row; alembic head matches; RLS isolation holds in the restored copy |
| Queue failure | `scripts/drills/queue_failure.sh` | PASS. HTTP 202 during the Redis outage; backlog drained after recovery with no loss or duplicates |
| Rollback | `scripts/drills/rollback.sh` | PASS as a **mechanism rehearsal only**: same image retagged `previous`; schema 0010→0009→0010 |

## Performance (V4-35): target not met

300 concurrent users, each with their own session, about 100,000 synthetic students and 1–3 s think time, on the shared sandbox:
- 114–131 requests/s.
- 0 server 5xx and 0 rate-limit false positives.
- p50 65–461 ms; **p95 0.47–2.0 s** depending on run and endpoint.

The proposed target of p95 < 500 ms is **not met** in this environment. See `docs/evidence/LOAD-SUMMARY.md`. A staging run is required.

## Accessibility

axe (`wcag2a`, `wcag2aa`, `wcag22aa`; serious and critical issues fail the test) runs on:
- the public home, Pathashala and login pages;
- every entitled module for School A and College C (the module sweep);
- the parent portal.

This run caught and fixed `scrollable-region-focusable` on data tables. Manual keyboard and screen-reader audits have not been done, so WCAG 2.2 AA is **not claimed**.

## Defects found and fixed in this checkpoint

- 15 generic workspace tables showed blank ("—") columns because UI keys didn't match the API fields. Fixed, and guarded by the column contract check in CI.
- The invoice list had no totals or student names. Added from authoritative line sums (no N+1), covered by `test_invoice_list_totals_match_lines_and_receipts_show_snapshot_names`.
- Parents landed in the staff app. They now go to the parent portal, and the sidebar is limited to the portal.
- The parent web portal could not show fees or receipts. Added dues, sandbox checkout and signed PDF download, with an e2e test.
- Date-only values rendered with "12:00 am". Fixed.

## Not covered (see `docs/known-issues.md`)

Live providers, S3/ClamAV profiles, native mobile device tests, cross-version rollback, staging load, and the full manual accessibility audit.
