# Decisions and assumptions

V4-40 lists the decisions that need the owner. Reversible engineering assumptions were recorded here and work continued. **Commercial, legal and provider decisions were not assumed**: those items are gated off and stay blocked until Manima decides.

## Owner decisions pending (Manima)

| Area | Decision needed | Current state in the build |
|---|---|---|
| Commercial | Pricing, quotas, add-ons, SLA, reseller policy | Plans are admin-configured with no hardcoded prices. Seed plans (`pathashala-starter`, `pathashala-growth`, `kalashala-pro`) are illustrative only. |
| Hosting | Region, account structure, budget | Terraform assumes AWS **ap-south-1** (assumption A1). Nothing has been applied. |
| Mobile | Distribution (stores, MDM), bundle IDs | Expo app builds locally. Store submission is an external step. |
| Payments | Gateway, mandates, lender/NBFC partner | A sandbox provider plus the Razorpay webhook contract are implemented. Live mode is disabled and needs credentials plus approval. Credit and mandates are gated adapters only. |
| Messaging | WhatsApp BSP, SMS, email provider and templates | A sandbox adapter with signed callbacks is in place. No live sends. |
| Other providers | GPS, biometric, OCR, e-sign, government APIs, live classes, Tally, Kokila model | Each sits behind a provider-readiness gate and has a feature key. Kokila has a placeholder HTTP adapter. |
| Institution policy | Board/university rules, fee allocation order, fiscal year, retention | Configurable per tenant. Seed values are synthetic. |
| Qualified review | Privacy/child data, finance, payroll statutory, lending | Not done. Statutory payroll formulas are versioned configuration and are not certified. |
| Release | SEC-17 reviewer sign-off; go-live approval for live data, payments and messaging | Pending (`docs/security/SEC-17-review.md`). |

## Engineering assumptions (reversible)

| ID | Assumption | Why | How to reverse |
|---|---|---|---|
| A1 | AWS ap-south-1, ECS Fargate, RDS PostgreSQL 16, ElastiCache, S3 + KMS | India data residency and a managed-service baseline (V4-35 proposes AWS) | Change `infra/terraform` variables or the provider |
| A2 | FastAPI modular monolith, not microservices | One release for all tenants; simplest correct isolation (V4-26) | Modules are separated by service and outbox boundaries |
| A3 | Server-side sessions (cookie + CSRF) for web; bearer tokens for mobile | Revocable sessions; SEC-08/14 | `core/access.py` |
| A4 | Refund model: `amount = paid + refunded + concession + collectible`; `paid_minor` is net of refunds; refunded service is not reopened as due | Matches T-05 and the "refund of cancelled service" semantics | `finance/ops.py` + T-05 test |
| A5 | Expand/contract migrations only; image rollback without schema downgrade | Safe rollback (V4-35) | `docs/runbooks/rollback.md` |
| A6 | Count queries capped at 10,000 (`total_capped`) | Large-tenant list performance | `core/pagination.py` `TOTAL_CAP` |
| A7 | Indic PDF text uses Noto fonts via reportlab, without complex shaping | No HarfBuzz renderer yet | Swap the renderer (known issue K4) |
| A8 | Rate limiter falls back to in-process limits if Redis is down | Keeps SEC-04 during a cache outage | `security/ratelimit.py` |
| A9 | Public names override the PDF spellings: "Aakshara Pathashala by Manima — School Management System", "Aakshara Kalashala by Manima — College Management System" | The person's instruction | UI copy |
| A10 | Traceability adds a status `informative` for context rows (precedence, illustrations) | V4-36 statuses do not cover non-requirement text | `scripts/traceability/rules.py` |
| A11 | Synthetic demo password and TOTP secret are documented in the README | Reproducible demo/e2e | Must be rotated or removed before any shared deployment |

## D-EDITION-01 Edition boundary for school/college features (2026-12-22)

College-only features (credits/SGPA, placements, OBE, research) are never enabled for a school through the
institution's own request, and school-only features never for a college: the request is refused with
`edition_incompatible`, and the Modules & features screen shows "Not part of your edition" instead of a request
button. Manima can still make an explicit compatibility grant (spec V4-18 "unless compatibility explicitly granted"),
but the platform preview lists it under `edition_compatibility_grants` and it always needs a second platform
approver. Reversible: change `edition_crossing()` in `modules/entitlements/service.py`.

## D-HR-01 Leave balance for a new calendar year (2026-12-22)

Leave balances were only created for the joining year, so staff leave in a later year always failed with
`insufficient_balance`. When a casual or sick leave is approved for a year with no balance row, the year's balance is
opened at the default entitlement (casual 12 days, sick 6 days) before deducting. Earned leave still needs an explicit
balance. Reversible: `YEARLY_LEAVE_DAYS` in `modules/people/routes.py`; institution-specific leave policy is a pending
configuration item.

## D-STORAGE-01 Local S3 profile and malware-scan outage behaviour (2026-12-22)

The `minio/minio` image pinned in the compose `s3` profile can no longer be pulled from Docker Hub. The S3 storage code
path is now tested against moto (in-process S3) on every CI run, and the deployment target stays AWS S3 with a private
bucket (Terraform). Choosing a replacement local S3-compatible image is deferred; reversible, no data impact.

When the malware scanner errors or is unreachable, uploads are refused with 503 `scan_unavailable` instead of being
stored as usable or reported as malware. Reversible in `core/uploads.require_clean`.

## D-CLOCK-01 Institution day is the IST calendar date (2026-12-22)

All V4 tenants are India-based, so "today" for attendance, gate passes, clinic day books, fees, periods and
rollover is `aakshara.core.clock.institution_today()` (Asia/Kolkata), not the server's UTC date. Before this,
between 18:30 and 24:00 UTC the gate and clinic day books showed the previous day. Reversible: when a tenant
outside IST is onboarded, read the tenant's `timezone` instead of the constant.

## D-CAMPUS-01 Campus policy applies to campus-scoped members (2026-12-22)

A campus feature policy can only turn a tenant grant off for one campus (there is no "on" mode), and Manima sets
it from the Control Centre (`PUT /platform/tenants/{id}/campus-policies`, audited). A member whose membership
lists campuses gets a feature only if at least one of those campuses still has it; tenant-wide members (no
campus list, such as the institution owner) keep the tenant result. Before this, the resolver supported campus
narrowing but no request path used it. Reversible in `entitlements.resolver.resolve_for_member`.

## D-SAAS-01 SaaS billing defaults (2026-12-22)

Default grace after trial expiry or an overdue Manima invoice is 7 days (`billing.service.GRACE_DAYS`); a signed
contract may set another value (V4-05.02.06, pending Manima). An overdue renewal invoice moves an active customer
to grace, never to paid. Cancellation is scheduled for period end by default and issued invoices keep their numbers.
Suspended and cancelled institutions keep core access: their own subscription and Manima invoices
(`GET /institution/subscription`) and a controlled ZIP export of their records (`GET /institution/data-export`,
new permission `tenancy.data.export`, audited). Reversible; no data impact.

## D-EVAL-01 On-screen evaluation of scanned answer scripts (2026-12-24)
Feature `exams.digital_evaluation` (both editions, off by default; on in the College C seed). The exam controller
opens a batch per paper and marks component; question maxima must add up to the component maximum. Scans are
malware-scanned uploads (purpose `answer_script`, PDF/PNG/JPEG, 40 MB cap). Blind batches show evaluators only a
random 8-character script code. Totals are computed on the server. Release writes totals into marks entry, needs marks
entry open, every script marked, and a releaser who marked none of the batch's scripts. Students do not see their
scanned script yet (open item). Reversible; no money or live data involved.

## D-LAB-01 Labs (2026-12-24)
Feature `campus.labs`. Teachers book labs (no overlapping periods) and record use and breakage. Lab staff
(store manager, campus admin) add items, restock and record stock counts with a reason. Stock cannot go below zero
(database check). The movement log is append-only. Naming a student on a breakage is a record only: any charge goes
through fee invoices. Reversible.

## D-BDAY-01 Birthday wishes (2026-12-24)
Feature `connect.birthdays`. Teachers see students in their own classes; HR, HOD and the office also see staff.
Only day and month are shown (date of birth stays sensitive). A wish is an in-app message only (student and
guardians, or the staff member), sent through Connect so preferences and migration mode apply, on the day only,
once per sender per person per year. 29 February birthdays show on 28 February in other years. Staff date of birth
is a new optional field on the employee record and in the staff CSV import. Automatic or SMS/WhatsApp wishes are not
built; they would need Manima's approval for external messaging.

## D-CCTV-01 CCTV register without video (2026-12-24)
Feature `campus.cctv`. The app keeps the camera register, append-only daily checks (gate/security staff) and footage
requests (reason, at most 24 hours, inside the camera's retention period). A different person with
`campus.cctv.approve` (principal, owner, campus admin) must approve before footage is viewed on the institution's own
recorder, and the outcome is recorded. No stream URL, recorder password or video is stored or shown. A live viewing
integration needs a provider, credentials and Manima approval.

## D-RECEIPT-02 Receipt cancellation is maker-checker (2026-12-24)
Cancelling a receipt (which reverses its payment) is now two steps: a cashier or finance user asks with a reason
(`POST /receipts/{id}/cancel-request`), and someone with `documents.receipt.cancel` who neither asked nor collected the
payment approves or rejects (`POST /receipts/{id}/cancel`). Before this, one accountant could cancel alone, including
money they had collected themselves (V4-12.02.02). Behaviour change for the receipts screen: "Cancel" became
"Ask to cancel" plus "Approve cancellation".

## D-BANK-01 Salary bank account changes (2026-12-24)
HR, or the employee for their own record, asks; a payroll officer (`people.salary.administer`) who did not ask and is
not the employee approves. Only the last four digits and bank name are stored; one pending change per employee.

## D-BUDGET-01 Budgets on purchase requests (2026-12-24)
Feature `finance.budget` (off by default). Budget per head and financial year with an optional per-request limit.
Committed = approved or ordered requests. Approving a request that goes over the budget or the limit needs
`finance.budget.approve` (owner or accountant also holding procurement approval); the requester never approves.
Budget cannot be lowered below what is committed. Budget amounts are not money movements, so no ledger posting.

## D-REOPEN-02 — Locked-year reopen needs the named second person (2026-12-24)
Asking to reopen a locked year creates a request (areas: structure, enrollment, attendance, exams, timetable; 1–14 days; reason). Nothing opens until the named owner or principal, who is not the requester, approves. Only the approved areas open, until the end date. Archived years never reopen. Reversible: the area list can grow.

## D-LEAVE-02 — Leave evidence (2026-12-24)
Families upload a supporting document to `/academics/leave/evidence` (PDF/PNG/JPEG, malware scanned). Until attached it belongs to the uploader only; it can be attached to one leave request only. Staff who can see the student open it by a 5-minute signed link, and each view is audited. Evidence stays optional (assumption; a school may later require it above the principal threshold).

## D-DISC-01 — Discipline incidents are restricted records (2026-12-24)
Teachers and HODs report incidents for students they teach and see only the status of their own reports. Only the principal role reads the detail and closes an incident (and not one they reported). The owner's and auditor's wildcard read does not open them. Not exposed to reports, search or Kokila. Families are not shown incidents in-app; the principal records whether the family was informed.

## D-MIN-01 — Minimum necessary student fields for operational roles (2026-12-24)
Clinic staff see date of birth and blood group but not the home address. Clinic, gate, transport, library, hostel and driver roles never see institution-defined custom fields. Owner, principal and campus admin are unchanged.

## D-CAMPUS-02 — Campus transfer (2026-12-24)
`POST /students/{id}/campus-transfer` moves an active student to a class on another campus in the same year. The old enrollment stays as `transferred`, a new one starts with source `campus_transfer`, and the move goes on the timeline and in the audit history. Fee records stay with the institution.

## D-RET-01 — Retention matrix (2026-12-24)
Each institution keeps a rule per data area (financial, academic, admissions, health, counselling, discipline, communications, security, audit). There are no built-in periods: an area without an approved rule keeps everything. A rule needs a policy reference; the principal or owner proposes and a different person holding tenancy.retention.approve (the owner) approves. Only a preview of affected records exists; deletion is blocked-on-Manima C12.

## D-YEAR-02 — Year closing checklist (2026-12-25)
Moving a year from closing to locked checks: attendance registers published, attendance corrections decided, exam sessions published, no active enrollment without a year-end outcome, no disputed open fee line, no payment waiting for clearance or bank line in suspense, library books returned, leavers' hostel beds released, no reopen request waiting. Open items block the lock; only the institution owner can lock anyway, with a reason of at least 15 characters, and the overridden items are recorded. Academic close never touches fiscal periods. Rollover previews show unpaid dues and target-class capacity; dues stay on the original invoices (carry-forward journals: blocked-on-Manima C13).

## D-CAMPUS-03 — Campus transfer approval (2026-12-25)
Replaces the direct move in D-CAMPUS-02: a campus transfer is a request by someone who can see the student, decided by a different person who can act for the destination campus. Approval re-checks that the student has not moved since.

## D-ADM-02 — Counsellor lead scope (2026-12-25)
A counsellor (without principal/owner/campus-admin roles) can add activities only to leads assigned to them or not yet assigned; others' leads return 404. Stage changes are audited.

## D-EXAM-03 — Student clash in exam seating (2026-12-25)
Seating a paper is refused (`student_conflict`) when any of its eligible students is already seated for another paper at the same date and start period. Room and invigilator clashes were already refused.

## D-FINEX-01 — Write-offs, petty cash and approval limits (2026-12-25)
The owner sets monetary approval limits per role for write-offs and petty cash top-ups (`/finance/approval-limits`). With no limit set, only the institution owner can approve; the product ships with no amounts. A write-off needs a reason, an uploaded supporting document and a different approver within limit; approval posts Dr 5500 Bad debts / Cr 1200 Receivable and reduces the line (stored with concessions in `concession_minor`; the write-off record tells them apart). Petty cash: expenses need a voucher and post Dr 5400 / Cr 1150; a top-up states the counted cash, any shortage needs an explanation and posts to 5410 on approval. Ledger records only. Security-deposit refunds are not built yet.

## D-FINCLOSE-02 — Fiscal close blocks on open items (2026-12-25)
Closing a financial year now refuses (`open_items`) while cheques are uncleared, bank lines are in suspense, manual journals or write-off/petty-cash requests are waiting, up to the year end. The closer may close anyway by acknowledging them with a reason of at least 15 characters (stored in the period checklist); locking always needs them cleared. The checklist also reports receivables, advances, deposits held and suspense for confirmation. Unbalanced journals are already refused by the database.

## D-TT-02 — Timetable change notices and qualified substitutes (2026-12-25)
Publishing a timetable compares it with the version it replaces and sends an in-app notice only to teachers whose slots changed and to active students of changed sections. Substitution candidates are free staff with those who teach the same subject listed first (`qualified`); a substitution can be assigned once, and the substitute gets an in-app notice.

## D-DEV-01 — Attendance readers have their own keys (2026-12-25)
Each biometric/RFID reader is registered by an attendance approver and given a key shown once; only its SHA-256 is stored. Readers post to `/api/v1/webhooks/attendance-devices` with `Authorization: Device <key>`; the reader's identity comes from the key, never from the request body, and a revoked reader is refused and audited. Staff upload of a reader's export stays as the manual fallback for readers that cannot connect.

## D-LMSMAP-01 — LMS grades reach official marks only through the exam controller (2026-12-25)
A grade sync only queues percentages. The exam controller maps a course to one component of an exam session open for marks: the latest synced percentage becomes marks out of that component's maximum (half-up), marks already entered are never replaced, and synced records are marked "mapped" so a repeat run adds nothing. The marks then follow normal moderation and second-person publishing.

## D-TIE-01 — Finance tie-out and linking recorded transfers (2026-12-25)
`GET /finance/reconciliation/tie-out` compares ledger receivables with collectible invoice lines, captured payments with valid receipts, gateway settlements with matched payments, and the suspense account with bank credits in suspense. Each difference is broken down into named items, and any amount left over is reported as unexplained. The tie-out exposed a real double-collection risk: a transfer that staff recorded from a UTR debits suspense, and when the same UTR later arrived on a bank statement it sat in suspense waiting to be "matched" again, which would have created a second payment. Bank import now links such a credit to the recorded transfer (same reference, amount and currency, not yet linked).

## D-ADM-03 — Admission fees, seat deposits, cancellation and document return (2026-12-25)
The application fee event did not carry what finance needs (no source key, lines or applicant reference), so it would have failed in the worker and no applicant invoice was ever raised; staff-entered applications raised no fee at all. Both now raise the fee in one shape, and the handler also accepts the older shape. A seat pool can carry a seat deposit charged when the family accepts the offer; it is credited to 2300 Security deposits held, not to income. On admission, admission-stage invoices move to the new student's account. Cancelling an application sends finance a review item listing each admission invoice with paid and unpaid amounts. Original documents can be recorded as returned (with a note) once an application is cancelled, rejected or declined.

## D-DOC-03 — Documents wrap long text instead of cutting it (2026-12-25)
The renderer cut every line at a fixed character count (120 for fields, 40 for fee descriptions) and did not measure width, so long names were silently truncated and could still run past the page edge. Renderer rl-2 measures each string and wraps it within the page, breaks over-long single words, keeps a QR code and a signature with its label on one page, and stays deterministic. Documents already issued keep their stored files and checksums; only new renders use rl-2.

## D-DEP-01 — Deposit refunds need evidence (2026-12-25)
Refunding a line whose fee head posts to 2300 Security deposits held (caution or seat deposit) requires an evidence file uploaded by the requester (for example the no-dues clearance or a deduction note), which is bound to that refund. The normal second-person approval applies, and the refund debits 2300. Any part of a deposit that is kept stays in 2300 until finance decides how to recognise it (a policy choice for Manima's accountants, not built in).

## D-ADV-01 — Applying an advance is an explicit staff action (2026-12-25)
Money paid beyond what was due stays as advance (2100). It was never applied to later invoices, so families who had overpaid still showed dues. `POST /finance/students/{id}/apply-advance` (finance.invoice.approve) now uses the advance on open dues, oldest payment first, in the normal due-date and priority order, records the allocations against the original payments (no new receipt) and posts Dr 2100 / Cr 1200. It is not automatic on invoice creation, so an institution can still refund an advance instead; making it automatic is a reversible choice.

## D-ORDER-01 — Payers can cancel an unpaid checkout (2026-12-25)
`POST /finance/orders/{id}/cancel` moves a created or pending order to cancelled. Dues are unchanged and no receipt is issued; a capture that still arrives afterwards is recorded, as for an expired order.

## D-PROC-02 — Procurement duties are kept apart end to end (2026-12-25)
The person who approved a purchase request or placed the order cannot confirm its delivery; whoever received goods on an order cannot record its supplier bill; and the bill is approved by someone who neither requested, approved nor received that purchase (403 `separation_of_duties`). Store staff still receive goods; a second campus admin or the owner approves bills.

## D-CHG-01 — Module charges reach finance in the shape modules send (2026-12-25)
Events, hostel damage, library fines and canteen sales sent `finance.charge_requested` without `source_key` and with `fee_head_code`, so the handler failed and no invoice was ever raised. The handler now reads `source_key`, or `<source.type>:<source.id>` for older events, accepts `fee_head_code`, and bills a head the institution has not set up as "Other charges" with the module's description. Emitters now send `source_key`.

## D-EVT-01 — Event permission and cancellation (2026-12-25)
For an event that needs parent permission, a registration by the child's own verified guardian records their consent; one made by staff or the student holds a seat as `awaiting_consent` and no fee is charged until a guardian gives permission (`POST /campus/events/{id}/registrations/{rid}/consent`, audited). Cancelling an event emits `finance.charge_cancelled`: the unpaid part is cancelled with a reversing journal, and money already collected opens a refund request for the accountant, who refunds it against the original payment through the normal approval. Nothing is refunded automatically.

## D-PICKUP-02 — The gate never waves a pickup through on missing evidence (2026-12-25)
A pickup entry can name one of the child's guardians (`guardian_id`, must be linked to that child). At the gate that guardian link is re-checked: an unverified, ended or restricted link (`can_view` false, used for custody restrictions) refuses the pickup with `guardian_link_inactive`. When a phone number is on file and the gate did not enter it, the answer is `identity_unverified`; an entry with no identity detail at all is `identity_unverifiable`. Every refusal says "send to the office" and is written to the gate log.

## D-FEEVIEW-01 — Families see their payment schedule (2026-12-25)
`GET /finance/guardian/fee-summary` now includes each child's active or paused instalment plans and marks disputed lines, so a family sees dues, disputes, schedule and receipts in one place. Plans appear only when `finance.flex` is enabled.

## D-CACHE-01 — Feature cache expiry (2026-12-25)
Effective features are cached per configuration version. An entry now also expires at the next scheduled start or end of an override and after 30 seconds. Before this, a scheduled change never took effect while cached, and changes that do not bump the version (platform emergency blocks, campus policies, provider readiness) reached only the API process that cleared its own cache. Results computed for an explicit time are no longer cached.

## D-RESULT-02 — Families see how a result was worked out (2026-12-25)
`GET /exams/students/{id}/results` now returns, per subject, each component's entered mark or code, moderation and the mark that counted, plus the rule version, pass mark, rounding and ranking method. The parent portal shows it under "How these marks were worked out".

## D-FORM-02 — Form file answers and closing time (2026-12-25)
A file answer must be an upload made by the same signed-in respondent through `POST /studio/forms/uploads` (PDF/PNG/JPEG, 5 MB, malware-scanned); it is bound to that one submission, so it cannot be reused or point at someone else's file. Before this, any well-formed id was accepted. Public forms take no files (an anonymous upload path would need its own abuse controls). A form version can carry `closes_at`; after it, answers are refused with `form_closed`, and retiring a version keeps the answers already received.

## D-ADM-04 — Separate admission reviewer role (2026-12-25)
New tenant role `admission_reviewer` (admissions.application.read/review, seat and offer read). Reviewers assess applications and documents; they cannot run leads, create applications, change seat capacity, or make or approve offers. Counsellors keep lead and application work without review; principals or owners approve.

## D-REG-01 — The feature registry is written by migrations (2026-12-25)
The registry rows (feature_definition, feature_dependency) were written only by the demo seed, so a deployment that runs only `alembic upgrade head` (the documented production path) had no registry and Manima could not grant any feature. `alembic/env.py` now writes the registry from code at the end of every upgrade that reaches head (`aakshara/registry/sync.py`), after validating unique keys, known dependencies and no cycles.

## D-REG-02 — Foundations cannot be switched off under enabled modules (2026-12-25)
Switching off student.master, academics.structure or guardian.access while modules that need them are on is refused with 409 `dependents_enabled` and the list of those modules; the operator switches those off first, each with its own impact review. Switching off any other feature that would strand enabled modules now needs a second approver.

## D-MIG-02 — Migrated opening balances reach the fee ledger, and reconciliation checks it (2026-12-25)
The migration engine announced opening balances as `{fee_head_code, source_ref}` while the finance handler required `source_key`, so every migrated balance dead-lettered and never became a due, yet reconciliation compared only the migration table and reported "Totals match". The engine now sends `source_key` (`ob:<fee head>:<source ref>`), the handler accepts both shapes, and reconciliation is balanced only when the fee ledger holds exactly the imported balances (`opening_balance_ledger_minor`, `opening_balances_not_posted`).

## D-API-01 Receipt send recipients and async job ids (2026-12-25)
`POST /receipts/{id}/send` now takes `recipient_id` (a current, verified guardian of the receipt's student). A typed
address is accepted only when it matches a contact on record (guardian, or an adult student's own login email);
anything else is 422 `recipient_not_linked`. Before this, any address could be typed. `template_id` is not accepted:
a receipt is delivered with the template version it was issued under, so sending cannot change its content.
Async responses (receipt send, bulk documents, migration jobs) all carry `job_id`.

## D-GATEPASS-01 Student gate passes (2026-12-25)
A guardian (own children only), a teacher (own sections) or the principal asks for a child to leave early, naming
someone on the child's pickup list (required under 18). A different person with `campus.gate.pass_approve`
(principal, campus admin, owner) approves or declines. At the gate, the pass works once, from 30 minutes before to
3 hours after the leaving time, at the child's own campus, and only after the collector passes the same checks as an
ordinary pickup (current entry, guardian link, last 4 phone digits or pass code). Anything else is sent to the
office and logged. Assumption: these window lengths are reversible settings for Manima to confirm.

## D-MIG-03 Past receipts and refunds in migration (2026-12-25)
A migration project may include a past receipts file (recognised by its receipt number column). Each row needs a
student in the same import (or migrated before), a unique receipt number, a real past date and a positive amount.
Imported rows go to `migration_fee_history` for reference (staff Student 360 > Fees, "Earlier receipts") and never
post to the ledger, because the migrated opening balance is already what remains due. Reconciliation is balanced only
when student counts, enrolments, opening balances (table and ledger) and past payment/refund counts, totals and
receipt numbers all match.

## D-FAC-02 Equipment with bookings and approval (2026-12-25)
A booking can include shared equipment; the room and equipment are reserved together or not at all, and cancelled
together. A resource marked "needs approval" holds bookings as requests (which may overlap) until a facilities
administrator other than the requester approves; approval re-checks clashes. Administrators' own bookings are
confirmed directly, since they hold the approval right.

## D-EXDESK-01 Exam desk ledger (2026-12-25)
Question papers and answer booklets are tracked per paper in an append-only ledger (`exam_desk_movement`): received
at the desk, handed to a seated room's assigned invigilator, returned used or unused, or spoiled. Question papers leave
the desk only on the paper's date (institution day). Balances are computed, never edited. The desk closes only when
every room has nothing outstanding, or with an explanation, which is recorded as a booklet incident per room.

## D-FUNNEL-01 Institution enquiry stages (2026-12-25)
Each institution keeps its own enquiry stages (names, order, extra working stages such as "Entrance test") in
tenant settings. New enquiry (first), Applied (set only when an application starts), Enrolled, Lost and Waitlisted
are fixed because the system relies on them. Lost and Waitlisted always need a reason; when the institution keeps a
reasons list, the reason must come from it. A stage that still holds enquiries cannot be removed. Principals, campus
admins and owners configure; counsellors only move enquiries.

## D-MEAL-01 Meal plans, tokens and day close (2026-12-25)
A meal plan is billed once to the family's account through finance (fee head CANTEEN, outbox charge); cancelling it
cancels the unpaid part and sends any collected part to a refund request (D-CHG-01). The counter serves one token per
student, meal and institution day, only while an active plan covers it, and shows the student's recorded allergen
names (not severity or notes) so nothing unsafe is served. For this, the store manager role can look up students
(masked like other operational roles). The day close compares cash sales with cash counted (a difference needs a
note) and then that counter takes no more sales or tokens for the day. Spending a prepaid balance at the counter is
not built yet: counter sales are cash or billed to the family's account.

## D-PORT-01 — Achievements and portfolio (V4-07.04.02)
- Staff (class teacher for own sections, HOD, principal, owner) or the student record an achievement with an optional scanned certificate (purpose "evidence", bound to the achievement once attached so it cannot be reused). Guardians cannot record.
- A different person with students.portfolio.verify verifies or rejects it (separation_of_duties). Only verified entries reach families; a student also sees their own pending submissions.
- House points on a verified achievement are added to the student's house club once, with a club.points audit entry. Students cannot attach house points. Award dates cannot be in the future.
- Reversible assumption: categories and levels are a fixed list (academic, sports, arts, service, leadership, other; class to international). Feature key student.portfolio (off by default).

## D-LOCK-01 — Locked reads refresh the loaded row
- Fault found by CI at 25e64c1: two approvers acting on one refund at once could both get 200. The route loaded the refund, then re-read it FOR UPDATE; SQLAlchemy kept the already-loaded attributes, so the second approver saw the old version after the first committed.
- Fix (aakshara/db.py): every ORM SELECT ... FOR UPDATE runs with populate_existing, so a locked read always reflects the database row. Covers all ~120 locked reads at once. Test: test_locked_reads_refresh.py (fails without the fix).

## D-DRAIN-01 — Switching a feature off stops queued work (V4-32.16.04)
- When Manima switches a feature off, the entitlements.changed worker cancels that feature's queued jobs (bulk documents, migration jobs) and suppresses queued messages on a switched-off channel (reason feature_disabled), with an entitlement.drained audit entry.
- Every worker re-checks the feature when it starts, so scheduled switch-offs and work queued just before the switch are refused too. A replayed job event never restarts a cancelled job; switching back on does not resurrect it.
- Never drained: records (rows are kept), payment/refund provider callbacks, delivery receipts and data exports, which are history rather than new actions.
- Code: aakshara/modules/entitlements/drain.py. Test: test_disable_drains_work.py.

## D-REPSCHED-01 — Scheduled report exports run on their own (V4-22.01.06, V4-22.04.02)
- Before: schedules only ran when someone pressed "Send now", and nothing checked the "Scheduled exports" (export.scheduled) feature.
- Now a scheduler task (hourly, aakshara.report_schedules) runs due daily/weekly/monthly schedules as their author. Each run re-checks every recipient's permissions and the dataset's feature; a recipient who lost export rights gets a "denied" entry, not a file. If the author can no longer author reports, the schedule is paused and audited.
- Creating, sending or auto-running a schedule needs export.scheduled. Demo school-a has it in its plan; school-b and college-c do not, and the Reports screen says so.
- Links stay personal, expire after 2 days, can be revoked, and every download is audited.

## D-DOC-04 — Receipts carry the academic year
- Fault: every real receipt stored academic_year as blank, although the built-in layout prints it. Now taken from the learner's enrolment in the running year (draft next-year copies are ignored); corrected receipts take it the same way.
- Which fields print is still decided by the institution's published layout.

## D-FAC-03 — Recurring bookings, hire charges and usage (V4-17.01.02)
- A booking can repeat weekly for up to 30 more weeks. Every week (with its equipment) is booked or none is; a clash names the week. Turnaround buffers apply to every week.
- Cancelling a slot releases that week only (with its equipment); "all weeks" releases every remaining week. Past weeks stay as history.
- Resources can carry an hourly hire charge. It is recorded on each slot and totalled in the usage report; it is not invoiced (reversible assumption: invoicing outside hirers needs a finance-approved fee head and customer record first).
- Usage report (facility administrators): bookings, hours, cancellations, requests, charges, and use of an 8-hour institution day.

## D-LOST-01 — Lost & found claims (V4-17.02.04)
- Faults fixed: an item photo could point at any stored file (never checked), only administrators could claim (families and students had no access), claims were not tied to the person making them, and nobody recorded who collected an item.
- Now: photos and claim proof are uploads scanned clean and bound to the item. Faculty, guardians, students and the principal can see found items and claim one. The list shows only item, place and date (a claimant also sees their own claim). Hidden marks, photos, proof and claimant details are for the desk, and every look at them is audited.
- A different desk person must check a claim than the one who made it. Collection records the name of the person collecting, whether ID was checked, and who handed it over.
- Unclaimed items can be disposed of after 30 days with a reason (reversible assumption); the record is kept.
- Screens: Facilities page "Lost & found" tab; parent/student portal tab.

## D-MAINT-01 — Maintenance jobs, plans and safety incidents (V4-17.01.03, V4-17.01.04)
- Students can now report problems and see their own reports (API; the student portal screen is still to come). Jobs can link to an asset in the register. Vendor, spare parts and their cost are recorded on the job, and the asset's history totals them. Starting a repair marks the asset "repair" and fixing it returns it to "in use", with asset movements.
- Planned maintenance and inspections repeat every N days. The hourly sweep (and an admin button) opens a job when one falls due and moves the plan to its next date. An inspection cannot be closed without a pass/fail result.
- Fault fixed: a safety incident used to reach anyone only when its 4-hour deadline passed, and the principal (read-only) could not see it at all. Now it notifies the principal and campus administrators the moment it is reported, and the principal sees every safety incident. Other staff and students still see only their own jobs.

## D-TEAM-01 — Team training, fixtures and travel consent (V4-17.02.01)
- Teams and clubs get a schedule of training sessions and fixtures (opponent, competition, venue, home/away). The club's coach or a sports administrator runs it; other teachers cannot. Faculty can now read events and teams.
- An away fixture asks each member's verified guardian for travel consent (family portal "Teams" tab). A child cannot be marked present for an away fixture without it, and consent closes when the fixture starts.
- Attendance is only for the team's members. Families see only their own child's line.
- A fixture result is recorded once. Awards go only to students marked present and become portfolio achievements waiting for a second person to verify (D-PORT-01). Certificates for verified achievements use the existing document engine (not changed here).
- Not built in this step: event ticketing for outside visitors and an equipment issue log for teams.

## D-SEND-01 — A repeated send is delivered once
- Fault: each "send message" request used its own request id as the duplicate key, so a double click or a retried request delivered the same message twice.
- Now an Idempotency-Key header decides when given. Without one, the same message (event, template, purpose, content) from the same sender to the same person on the same channel within a 10-minute window is treated as one send. A deliberate resend after that window is a new message. Test: test_repeated_send_is_delivered_once.
