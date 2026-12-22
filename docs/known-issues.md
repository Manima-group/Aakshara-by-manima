# Known issues and deployment readiness

This is the honest state of `develop/aakshara-v4`. **Full delivery is not declared.** Requirement-level status is in `docs/traceability-summary.md`. Only 63 of 1,542 atomic spec requirements are proven by a human-verified passing test. 122 are blocked on providers or owner decisions, and none are `accepted` because Manima sign-off is pending.

## Known issues

Items waiting on credentials or Manima authorisation are listed together in [blocked-on-manima.md](blocked-on-manima.md).

| ID | Area | Issue | Impact | Next step |
|---|---|---|---|---|
| K1 | Performance (V4-35) | p95 < 500 ms **not met** in the shared 4-vCPU sandbox (p95 0.5–2.0 s with 300 users, high variance; 0 server errors, 0 rate-limit false positives) | Unknown on production-sized infrastructure | Rerun `scripts/load` on staging with a separate DB and load generator |
| K2 | Traceability | 1,275 atomic rows are `implementing`: they sit in built modules but lack a verified per-sentence test | Coverage claims are limited to the 63 tested rows | Extend `docs/traceability/verified_map.csv` as tests are reviewed; add tests for partial rows |
| K3 | Payments | Razorpay sandbox verification pending credentials; mandates and credit are gated only | No live payments (by design until approval) | Manima provides test keys; run provider UAT |
| K4 | Documents | Indic scripts in PDFs are not shaped (reportlab); Telugu/Devanagari conjuncts may render incorrectly | Receipts and certificates in Indic languages | Adopt a HarfBuzz-capable renderer |
| K5 | Storage / scanning | S3 (MinIO profile) and ClamAV profile not exercised in this sandbox (registries blocked) | The local private volume and sandbox scanner are verified | Run the `s3` and `scan` profiles in CI or staging |
| K6 | Images | OS package upgrade (`OS_UPGRADE`) runs only in CI; local builds skip it (mirrors blocked here) | API image Trivy findings are Debian base packages | CI builds with `OS_UPGRADE=true` |
| K7 | Web client | Generated OpenAPI types (`src/lib/api-types.ts`) are not yet used for response typing | Type drift is caught only by the e2e column checker | Adopt typed responses incrementally |
| K8 | Migration / admissions | OCR and external migration connectors not built; Kokila real model adapter is a placeholder | Manual entry and file imports only | Provider decisions (V4-40) |
| K9 | Mobile | Native store builds, push notifications and device tests (airplane mode, device loss) not run | Mobile is verified by typecheck and audit only | EAS builds + device test plan |
| K10 | Rollback drill | Rehearsed with the same image retagged as `previous` (mechanism only) | Not a cross-version rollback | Repeat on staging between two real releases |
| K11 | UI coverage | Resolved 2026-12-22: every nav module now has a dedicated screen (last batch b49db99 to 4c1499f). Generic workspace remains only as a fallback for new modules | — | Keep the per-module screen tests and the CI page sweep |
| K12 | Accessibility | axe checks on public pages, the module sweep and the parent portal; full keyboard and screen-reader journeys not scripted | WCAG 2.2 AA not claimed | Manual assistive-technology audit |
| K14 | Dependencies | pillow 13.0.0 (pulled in by reportlab for PDF rendering) has CVE-2026-137940 (integer overflow) with no fixed release yet; the CI audit ignores only this ID | Image decoding inside PDF rendering (e.g. an uploaded branding logo) | Bump pillow and drop `--ignore-vuln` in `.github/workflows/security.yml` when a fix ships (Dependabot will open the PR) |
| K15 | Object storage image | The compose `s3` profile pins `minio/minio`, which is no longer pullable from Docker Hub ("repository does not exist", 2026-12-22). The S3 code path is verified against moto in `test_sec13_s3_storage.py`; the deployed target is AWS S3 (Terraform, private bucket) | Local `--profile s3` does not start | Use AWS S3 in staging; for local S3 pick a maintained S3-compatible image (decision recorded in decisions.md) |
| K13 | Demo secrets | The README documents the synthetic demo password and TOTP secret | Unsafe on any shared deployment | Disable `SEED_DEMO` and rotate before staging |
| K16 | Data model | Child tables reference parents by id only; there are no composite (tenant_id, id) foreign keys. RLS WITH CHECK pins each row's own tenant_id and every service loads parents through RLS first, but the database itself would accept a row pointing at another tenant's parent id | Defense in depth only (no API path found; covered by object-access tests) | Add composite FKs table by table in a dedicated migration series (V4-27.01.01) |

## Deployment readiness checklist (V4-38 release criteria)

| Gate | State |
|---|---|
| Fresh setup works from documented commands | Verified at fce7ff7 (`docs/evidence/fresh-checkout.md`) |
| Critical acceptance tests T-01..T-12 pass | Automated evidence passes (see test report). T-12 rollback is a mechanism rehearsal only |
| No cross-tenant leak | SEC-01/SEC-09 suites pass |
| Financial journals reconcile | Finance suite passes (journals balance, single receipt per collection, settlement variance to suspense) |
| Receipt history immutable | `test_new_template_does_not_change_old_receipt`, `test_reprint_marked_copy_and_receipt_immutable` pass |
| No unresolved critical/high security defects | CI security scans clean; human review pending |
| SEC-17 Manima reviewer sign-off | **Pending** |
| Staging deployed by reviewed CI, smoke + load | **Not done** (no cloud account approved) |
| Live data, payments, messaging approval | **Not given**: all remain sandbox/disabled |
| Customer-ready documentation and training | Drafts in `docs/training` and `docs/runbooks`; need Manima review |
