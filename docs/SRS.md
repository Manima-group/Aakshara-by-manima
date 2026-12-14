# Software requirements specification

**Source of truth:** *Aakshara SaaS Claude Master Specification v4* (77 pages: V4-01..V4-40 plus Appendix A, the retained V3), and the implementation brief's controls SEC-01..SEC-19. This SRS does not restate the spec. It defines the product boundary, actors and requirement structure, and it links each requirement to its atomic IDs in `docs/requirements/spec_catalog.csv` and its status in `docs/traceability.csv`.

## 1. Product
- One commercial multi-tenant SaaS with two editions on one release:
  - **Aakshara Pathashala by Manima — School Management System** (preschool to Class 12)
  - **Aakshara Kalashala by Manima — College Management System** (junior, degree, engineering, professional)
- One public website with a School/College choice. Manima operates the platform through the Manima Control Centre.
- **Out of scope until approved:** live payments, lending, messaging, GPS/biometric, government submissions, e-signatures and AI model calls. These are built as gated adapters (V4-01 product boundaries).

## 2. Actors
- **Platform:** platform owner, operator, approver, billing operator, support, auditor.
- **Institution:** institution owner, principal/director, campus admin, HOD, faculty, exam controller, accountant, cashier, admissions counsellor, HR, payroll, transport, librarian, hostel warden, placement officer, gate/security, clinic, migration admin, studio author, LMS admin, auditor.
- **Self-service:** guardian, student.
- **Public:** visitor and applicant.

`docs/reference/permissions.csv` holds the exact permissions per role (default deny, MFA flags).

## 3. Functional requirements (by spec section)

| Area | Spec | Atomic IDs | Feature keys (registry) |
|---|---|---|---|
| Product contract, design system, shell | V4-01..03 | `V4-01.*`..`V4-03.*` | core.*, ui (non-runtime) |
| Control Centre, entitlements | V4-04, A pp24-27 | `V4-04.*`, `A-24..27.*` | saas.subscription, registry |
| SaaS commercial operations | V4-05 | `V4-05.*` | saas.* |
| Admissions and public portal | V4-06, A p3 | `V4-06.*` | admissions.* |
| Student lifecycle and rollover | V4-07 | `V4-07.*` | student.master, academics.rollover |
| Teaching, attendance, timetable | V4-08 | `V4-08.*` | academics.* |
| Examinations | V4-09 | `V4-09.*` | academics.exams, exams.* |
| LMS | V4-10, A pp28-30 | `V4-10.*`, `A-28..30.*` | lms.* |
| Fees and collections | V4-11, A pp6-8, 21 | `V4-11.*` | finance.* |
| Accounting and controls | V4-12, A p9 | `V4-12.*` | finance.ledger, finance.accounts, finance.reconcile |
| Receipts and Document Studio | V4-13, A pp18-23 | `V4-13.*`, `A-18..23.*` | documents.* |
| HR and payroll | V4-14 | `V4-14.*` | people.* |
| Campus services | V4-15..17 | `V4-15..17.*` | campus.* |
| College capabilities and career | V4-18 | `V4-18.*` | academics.credits/obe/affiliation, career.* |
| Regulatory readiness | V4-19 | `V4-19.*` | integration.gov (exports only) |
| Studios (forms, workflow, reports, website) | V4-20..22 | `V4-20..22.*` | studio.* |
| Connect and Kokila AI | V4-23, A p5 | `V4-23.*` | connect.*, ai.* |
| Migration Centre | V4-24, A pp31-33 | `V4-24.*`, `A-31..33.*` | migration.* |
| Mobile and offline | V4-25 | `V4-25.*` | mobile.* |

## 4. Non-functional requirements
- **Security:** SEC-01..SEC-19 (`docs/security/controls.md`) and V4-34.
- **Data model and API conventions:** V4-27..29. Generated ERD and route inventory are in `docs/reference/`.
- **Performance (proposed targets, V4-35):** 100 tenants, 100,000 active students, 500 concurrent sessions, 300 concurrent assessment submissions. API p95 < 500 ms for indexed reads and writes; p95 < 2 s for dashboards. Status: not met in the sandbox (`docs/evidence/LOAD-SUMMARY.md`).
- **Availability and recovery (proposed):** 99.9% monthly; RPO ≤ 15 min, RTO ≤ 4 h.
- **Accessibility:** WCAG 2.2 AA target, validated rather than claimed (V4-02).
- **Localisation:** English, Telugu and Hindi UI fonts (Noto). Indic PDF shaping is a known issue (K4).

## 5. Acceptance
- Minimum acceptance is T-01..T-12 (V4-36) plus each section's acceptance paragraph.
- A requirement is `accepted` only with verified evidence **and** Manima sign-off. Today 0 rows are accepted. `docs/test-report.md` maps T-01..T-12 to evidence.

## 6. Open decisions
See `docs/decisions.md`. Owner decisions from V4-40 are not assumed.
