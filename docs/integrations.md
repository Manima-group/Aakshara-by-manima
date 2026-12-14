# Integration register

Status values: **simulated** (an in-repo sandbox adapter returns labelled sandbox results), **contract** (provider schema and signature handling implemented from official docs and tested with fixtures, but never called live), **live** (approved and configured; none yet). A feature that needs a provider is blocked for live actions until its readiness is set by a Manima platform operator with credentials in the secret manager.

| Integration | Feature key(s) | Status | Evidence | To go live |
|---|---|---|---|---|
| Payment gateway (sandbox) | finance.pay, finance.qr | simulated | `test_sec19_payment_webhooks.py`, parent e2e | n/a (demo only) |
| Razorpay | finance.pay | contract | `test_razorpay_signature_contract` (HMAC-SHA256 of the raw body, per https://razorpay.com/docs/webhooks/validate-test/) | Test keys + webhook secret, sandbox UAT, Manima approval |
| Mandates / autopay | finance.autopay | simulated (gated) | `test_credit_and_mandates_gated` | Provider selection, approval |
| Lending / AAkshara Credit | finance.credit | gated only | `test_credit_and_mandates_gated` | Regulated partner, legal review |
| SaaS billing gateway | saas.subscription | simulated | `test_saas_billing_webhook_verifies_signature` | Provider + approval |
| WhatsApp / SMS / email | connect.whatsapp, connect.sms, connect.email, documents.whatsapp | simulated | `test_delivery_pipeline_and_signed_callback`, `test_delivery_failure_never_touches_payment` | BSP account, approved templates, consent policy |
| Kokila model service | ai.kokila | placeholder adapter (`KokilaHttpAdapter`) | `test_kokila_*` use the deterministic local engine | Model contract, data processing agreement, consent policy |
| CAPTCHA | public forms | simulated (`sandbox-pass`) | `test_demo_enquiry_requires_valid_captcha` | Turnstile or hCaptcha keys |
| Malware scanning | uploads | simulated (EICAR) / ClamAV profile | `test_upload_rejects_spoofed_type_oversize_and_malware` | Run the `scan` profile or a managed scanner |
| Object storage | files | local private volume (verified); S3/MinIO (not verified here) | `test_signed_links_expire_and_cannot_be_tampered` | S3 bucket via Terraform |
| GPS / telematics | campus.gps | gated | `test_gps_requires_its_own_entitlement` | Vendor + device contracts |
| Biometric / RFID attendance | integration.biometric, academics.attendance | device-event ingestion with dedupe (no vendor) | `test_device_events_deduped_and_never_overwrite_manual` | Vendor SDK/API |
| LTI / SCORM / live classes | lms.interop, lms.live | gated adapters | `test_provider_gated_adapters` | Tool registrations / meeting provider |
| OCR (admissions, migration) | migration.ocr (admissions OCR has no key yet) | not built | — | Provider selection |
| Government / board / university reporting | integration.gov | export with lineage; no direct submission | `test_regulatory_export_missing_fields_lineage_no_submission` | Official formats + approval |
| Accounting export (Tally-compatible) | integration.tally | not verified | — | Format verification with an accountant |
| Digital signature / DigiLocker | integration.signature | not built | — | Provider + legal review |
