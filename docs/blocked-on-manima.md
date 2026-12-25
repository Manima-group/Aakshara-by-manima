# Items waiting on credentials or Manima authorisation

Updated 2026-12-22. Everything below is built and tested as far as possible without the missing credential or
decision. Live access stays disabled until each item is cleared. Nothing here was enabled on assumption.

## Needs Manima authorisation

| # | Item | What is ready | What Manima must do | Controls / requirements |
|---|---|---|---|---|
| A1 | Security reviewer sign-off | SEC-01..19 evidence in `docs/security/controls.md` and `docs/evidence/` | Review and sign `docs/security/SEC-17-review.md` | SEC-17, V4-38 |
| A2 | Live student data | Synthetic tenants only; migration centre verified on synthetic files | Approve the first real institution import (and its DPA) | V4-24, V4-34 |
| A3 | Live payments | Razorpay order/webhook flow verified with signed fake events; sandbox labels on screens | Approve go-live and supply the merchant account | SEC-19, V4-11 |
| A4 | External messaging | Templates, consent, quiet hours and queue verified; delivery is simulated | Approve sending and pick the WhatsApp BSP / SMS / email providers | V4-20 |
| A5 | Production / staging deployment | Terraform for AWS ap-south-1, compose stack, drills (backup, restore, rollback) | Approve the AWS account, region and spend | SEC-08, V4-35 |
| A6 | Open product decisions | Assumptions recorded in `docs/decisions.md` (V4-40 list) | Confirm or change each recorded assumption | V4-40 |
| A7 | Customer acceptance | Traceability shows `tested`; `accepted` comes only from `docs/traceability/acceptance.csv` | UAT and sign-off per module | V4-38 |

## Needs credentials or accounts

| # | Item | Status today | Needed |
|---|---|---|---|
| C1 | TLS at the edge, HSTS on the real domain | Headers and redirects tested in app; TLS terminates at the load balancer | Domain + ACM certificate on staging (SEC-08) |
| C2 | CAPTCHA | Server-side check tested with a simulated token (`sandbox-pass`) | Turnstile or hCaptcha site/secret keys (SEC-11) |
| C3 | Object storage | S3 path verified on moto (private, SSE, short presigned links); local MinIO image no longer pullable (K15) | AWS S3 bucket in the approved account (SEC-13) |
| C4 | Virus scanning in deployment | Verified against real ClamAV 1.4.7; scanner outage refuses uploads (503) | ClamAV service in staging (SEC-16) |
| C5 | Payment provider | Signature contract tested (SEC-19) | Razorpay sandbox, then live keys |
| C6 | Kokila hosted model | Rule-based tools work and are scoped; hosted model adapter off | Model provider account and data-processing approval |
| C7 | Government portals (UDISE+, AISHE, scholarships) | Exports built; no portal calls | Authorised portal access |
| C8 | Mobile release | Expo app in `apps/mobile`; no device or store builds yet | Apple/Google developer accounts, signing keys, push provider |
| C9 | Staging load test | p95 target not met on the shared 4-vCPU sandbox (see `docs/evidence/LOAD-SUMMARY.md`) | Staging-sized environment to rerun V4-35 |
| C10 | pillow CVE-2026-137940 (K14) | Ignored only for this ID in CI | Upstream fix release |
| C11 | CCTV live viewing | Camera register, checks and approved footage requests built; no video in the app (D-CCTV-01) | Recorder/VMS provider API, credentials and a privacy review before any live or recorded view is shown |
| C12 | Retention deletion | Retention rules per data area with owner approval and a preview of affected records (D-RET-01); nothing is deleted | Legal/education-policy review of each period, backup expiry aligned to the same rules, and Manima approval before any purge job is switched on |
| C13 | Fee carry-forward journals at rollover | Dues stay payable on the original invoices and the rollover preview shows them; no invoice is copied (D-YEAR-02) | Approved accounting policy for carry-forward entries (V4-07.02.04) |
