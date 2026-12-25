# Outbox topics (W1: finance, receipts, Document Studio)

Every handler runs in the tenant's RLS context (`dispatch_tenant`). It is idempotent on the stated key and is retried with backoff, then dead-lettered.
Money is in integer minor units. `currency` defaults to `INR`.

## Consumed by finance

| Topic | Payload | Idempotency | Effect |
|---|---|---|---|
| `finance.provider_event` | `{provider_event_id}` | provider_event row lock + UNIQUE(provider, account, provider_payment_id) | Matches account, order, amount and currency, then posts Payment + Journal + Receipt. A mismatch sets the event to `flagged` with no payment. |
| `finance.charge_requested` | `{student_id, amount_minor, source_key, fee_head? (or fee_head_code?; unknown head = "MISC"), description?, due_date?, currency?, module?}` | invoice number `CHG-<sha(source_key)>` | Creates an invoice (Dr 1200 / Cr fee-head income). |
| `finance.charge_cancelled` | `{source_key, student_id, reason, source?}` | per invoice line (`chgcancel:<line>`) | Cancels the unpaid part of the `CHG-` invoice (Dr fee-head income / Cr 1200); a collected part emits `finance.refund_requested` (`chgrefund:<line>`) for the accountant. |
| `finance.payroll_posting_requested` | `{run_ref, gross_minor, period?, run_id?, currency?}` | journal ref `payroll:<run_ref>` | Posts Dr 5300 Salaries / Cr 2400 Payroll payable. |
| `admissions.fee_due` | `{source_key, lines:[{fee_head?="ADMISSION", amount_minor, description?}], applicant_ref?, student_id?, currency?}` | invoice number `ADM-<sha(source_key)>` | Creates an admission invoice. It may be pre-student, using applicant_ref. |
| `migration.opening_balance` | `{student_id, amount_minor (>0 dues, <0 advance), source_key, as_of?, fee_head?}` | `OPB-<sha>` invoice, or payment reference `opb-adv:<sha>` | Sets provenance `migration` against 3000 Opening balance equity. It issues **no receipt** and sends **no notifications**. |

## Emitted by finance or documents and consumed by documents

| Topic | Payload | Effect |
|---|---|---|
| `documents.render_receipt` | `{receipt_id}` | Renders the PDF from the immutable snapshot plus the pinned template version, then stores it privately with a SHA-256 checksum. A retry keeps the same receipt. |
| `documents.render_issue` | `{issue_id}` | Renders the PDF of an issued governed document. |
| `documents.issue_requested` | `{doc_type, subject_type: student/employee/applicant, subject_id, source_key, data?, requested_by?, auto_issue?=false}` | Issues the document, idempotent on `source_key`. `report_card` and `transcript` require `data.source == "published_result"`. |
| `documents.bulk_job` | `{job_id}` | Processes pending items with per-item isolation. A retry re-queues only the failed items. |
| `documents.deliver` | `{attempt_id, recipient}` | Delivers through the sandbox WhatsApp/email adapter. It honours consent and migration mode, and retries up to 3 attempts. It never touches the payment or the receipt. |

## Notes

- **Webhook ingestion.** Ingestion (`POST /api/v1/webhooks/payments/{provider}/{account_ref}`) verifies the signature on the raw body first. It resolves the tenant through the SECURITY DEFINER function `payment_account_lookup`, inserts `provider_event` (UNIQUE tenant, account, event id) and emits `finance.provider_event`. In migration mode the event is stored as `parked` and not emitted.
- **Razorpay.** The adapter checks `X-Razorpay-Signature`, which is the hex HMAC-SHA256 of the raw body under the webhook secret (https://razorpay.com/docs/webhooks/validate-test/). Status: contract implemented, sandbox verification pending credentials.
- **PDF fonts.** Rendering uses reportlab with Noto Sans when it is installed, otherwise DejaVu Sans, otherwise Helvetica. Limitation: reportlab does not shape complex Indic scripts, so Telugu and Devanagari conjuncts need a HarfBuzz-capable renderer later.
