"""Mapping rules: atomic spec requirement -> feature, owner, tests and status hints.

Rules are evaluated in order; the FIRST rule whose `ids` regex matches the requirement ID and whose `text`
regex (case-insensitive, optional) matches heading+text wins. Keep specific rules above section defaults.

Status is NOT asserted here. build.py derives it:
  tested        every referenced test was found in the junit results and passed
  implementing  code exists (hint) but no passing test is mapped to this atomic row, or a mapped test failed
  blocked       needs an external approval / credential / provider (hint + blocker)
  planned       not built yet
  informative   context, precedence or illustration only; not a build requirement (documented extension)
`accepted` is only set by a Manima reviewer (docs/traceability/acceptance.csv), never by this generator.

feature_key: a registry key (docs/reference/features.csv) where one exists; otherwise an area tag such as
ui.*, ops.*, qa.*, delivery.*, data.model, api.contract, security, registry.features, platform.control_centre,
core.files, core.outbox, compliance.reporting, connect.hub, or a parenthesised context tag for informative rows.

Test references are substrings matched against junit "<classname>::<name>" (pytest and Playwright).
Tests attached by keyword/section rules are RELATED only and never make a row `tested`. A row becomes `tested`
only through docs/traceability/verified_map.csv (a human-checked mapping, verdict=full) or a rule with
verified=True (the T-01..T-12 acceptance rows, each checked against the test bodies).
"""
from __future__ import annotations

# ---- reusable test groups -------------------------------------------------------------------------------
SEC01 = ["test_sec01_rls"]
SEC02 = ["test_sec02_route_policy"]
AUTH = ["test_sec04_10_14_auth"]
HDR = ["test_sec07_08_18_headers"]
OBJ = ["test_sec09_object_access"]
FILES = ["test_sec11_13_16_public_files"]
WEBHOOK = ["test_sec19_payment_webhooks"]
ENT = ["test_entitlements"]
FIN = ["test_w1_finance"]
ADM = ["test_w2_admissions"]
ACAD = ["test_w2_academic_ops"]
EXAMS = ["test_w2_exams"]
RULES = ["test_w2_rules_solver"]
LMS = ["test_w3_lms"]
CONNECT = ["test_w3_connect_ai"]
CAMPUS = ["test_w4_campus"]
PEOPLE = ["test_w4_people"]
CAREER = ["test_w4_career"]
STUDIO = ["test_w5_studios"]
MIG = ["test_w5_migration"]
E2E_NAV = ["school-a owner: login + MFA", "school-b owner: Transport is not in the nav"]
E2E_AXE = ["has no serious or critical violations"]
E2E_MODULES = ["can open every entitled module without API errors"]

P = "implementing"
R: list[dict] = []


def rule(ids: str, text: str | None = None, **kw) -> None:
    R.append({"ids": ids, "text": text, **kw})


# ===== Informative / context rows (precedence, illustration, status statements) ===========================
rule(r"^V4-01\.02\.", hint="informative", feature="(spec precedence)")
rule(r"^V4-03\.0[1-5]\.", hint="informative", feature="(wireframe illustration)", owner="W6")
rule(r"^V4-03\.08\.03", hint="informative")
rule(r"^V4-13\.0[23]\.", text=r"illustration|UPI|\|", hint="informative", feature="documents.receipts", owner="W1")
rule(r"^V4-35\.03\.06", hint="informative")
rule(r"^V4-36\.02\.", hint="informative")
rule(r"^V4-37\.01\.", hint="informative")
rule(r"^V4-40\.0[234]\.", hint="informative", feature="(source register)")
rule(r"^A-01\.0[1-8]\.", text=r"reading guide|pages \d|status|v[23]\.0 addition|mission|one institution|manima ai-tech",
     hint="informative")
rule(r"^A-17\.0[1-3]\.", hint="informative", feature="(research appendix)")
rule(r"^A-(05\.05|06\.05|21\.07)\.", hint="informative", feature="(worked example)")

# ===== Decisions that need the owner (V4-40) -> blocked, not built by assumption =========================
rule(r"^V4-40\.01\.", hint="blocked", feature="(owner decisions)", owner="Manima",
     blocker="Owner decision required (V4-40); assumptions recorded in docs/decisions.md")
rule(r"^A-17\.0[45]\.", text=r"decision|approv|provider|pricing", hint="blocked", owner="Manima",
     blocker="Owner decision required (V4-40)")

# ===== Acceptance table T-01..T-12 (V4-36) ==============================================================
T = {
    "T-01": SEC01 + ["test_cross_tenant_id_is_404", "test_edition_compatibility", "test_school_b_admissions_feature_not_enabled",
                     "test_school_b_transport_not_enabled"] + E2E_NAV,
    "T-02": ["test_t02_disable_pay_blocks_new_orders_keeps_callbacks_and_refunds"],
    "T-03": ["test_t03_concurrent_last_seat_exactly_one_succeeds", "test_concurrent_bed_allocation_no_double_booking",
             "test_concurrent_issue_of_same_copy_one_success"],
    "T-04": ["test_duplicate_and_concurrent_deliveries_post_once", "test_invalid_signature_writes_nothing",
             "test_order_requires_idempotency_key_and_replays"],
    "T-05": ["test_t05_partial_refund_before_settlement_balances_and_single_receipt",
             "test_settlement_dedupe_variance_and_bank_suspense"],
    "T-06": ["test_new_template_does_not_change_old_receipt", "test_reprint_marked_copy_and_receipt_immutable",
             "test_delivery_failure_never_touches_payment"],
    "T-07": ["test_t07_learner_journey", "test_simultaneous_autosave_conflict_and_attempt_limit",
             "test_certificate_and_grade_sync_outbox_idempotent", "test_30_parallel_quiz_submissions"],
    "T-08": ["test_school_csv_full_lifecycle_with_interrupt_delta_and_cutover", "test_migration_mode_and_preferences_suppress",
             "test_migration_mode_parks_events"],
    "T-09": ["test_version_pinned_and_feature_disabled_mid_run", "test_rejection_concurrency_idempotency_and_cancel",
             "test_procurement_requester_cannot_approve", "test_expense_self_approval_blocked"],
    "T-10": ["test_rollover_preview_exception_approve_execute_rerun", "test_period_close_and_reopen_needs_second_person",
             "test_locked_year_rejects_edits"],
    "T-11": ["test_report_catalog_scope_injection_and_export_rules", "test_signed_links_expire_and_cannot_be_tampered",
             "test_kokila_tools_scoping_and_answers", "test_kokila_parent_own_child_only_and_audit_log",
             "test_validation_error_shape_has_no_internals"],
    "T-12": ["test_retry_backoff_dead_letter_and_single_replay", "test_redis_outage_falls_back_to_memory_and_still_limits",
             "test_dispatch_skips_unavailable_events", "test_provider_gated_adapters"],
}
for tid, tests in T.items():
    rule(r"^V4-36\.", text=rf"\b{tid} \|", feature=f"acceptance.{tid}", owner="QA", priority="P0", tests=tests, verified=True,
         evidence=("docs/evidence/drill-*.log" if tid == "T-12" else "pytest junit"))

# ===== Security and platform cross-cutting (keyword rules) ================================================
rule(r".", r"\bRLS\b|row[- ]level|tenant isolation|cross-tenant|no cross-tenant", feature="core.tenancy", owner="W0",
     priority="P0", tests=SEC01 + ["test_cross_tenant_id_is_404"])
rule(r".", r"argon2|password hash|mfa|multi-factor|csrf|session (revocation|lifecycle)|httponly",
     feature="core.identity", owner="W0", priority="P0", tests=AUTH)
rule(r".", r"deny by default|access policy|route.*polic|direct api", feature="core.rbac", owner="W0", priority="P0",
     tests=SEC02 + ["test_role_without_permission_denied"])
rule(r".", r"guardian.*(linked|own|only)|own child|idor|object[- ]level", feature="guardian.access", owner="W0",
     priority="P0", tests=OBJ + ["test_guardian_receipt_access_only_own_child_and_verify"])
rule(r".", r"field mask|masking|restricted field", feature="core.rbac", owner="W0", priority="P0",
     tests=["test_restricted_fields_masked_for_cashier"])
rule(r".", r"security header|content[- ]security|\bCSP\b|\bHSTS\b|\bCORS\b", feature="core.identity", owner="W0",
     priority="P0", tests=HDR)
rule(r".", r"upload|malware|archive expansion|zip|mime", feature="core.files", owner="W0", priority="P0",
     tests=["test_upload_rejects_spoofed_type_oversize_and_malware", "test_zip_bomb_and_traversal_rejected"])
rule(r".", r"expiring link|signed (url|link)|short-lived link|private storage", feature="core.files", owner="W0",
     priority="P0", tests=["test_signed_links_expire_and_cannot_be_tampered"])
rule(r".", r"captcha", feature="public.site", owner="W0", priority="P0",
     tests=["test_demo_enquiry_requires_valid_captcha"])
rule(r".", r"rate limit|throttl", feature="core.identity", owner="W0", priority="P0",
     tests=["test_login_generic_error_and_account_rate_limit", "test_redis_outage_falls_back_to_memory_and_still_limits"])
rule(r".", r"webhook|callback.*signature|signature.*(raw|verif)|payment replay|replay", feature="finance.pay",
     owner="W1", priority="P0", tests=WEBHOOK)
rule(r".", r"append[- ]only|immutable audit|audit (log|history|trail)|tamper", feature="core.audit", owner="W0",
     priority="P0", tests=["test_audit_log_is_append_only"])
rule(r".", r"prompt injection", feature="ai.kokila", owner="W3", priority="P2",
     tests=["test_kokila_prompt_injection_is_data_only"])
rule(r".", r"secret(s)? (scan|manager)|sbom|dependency.*scan|container scan|sast|dast", feature="ops.ci", owner="OPS",
     priority="P0", hint=P, evidence=".github/workflows/security.yml (CI run evidence)")
rule(r".", r"\.env\.example", feature="ops.repo", owner="OPS", priority="P0", hint=P, evidence=".env.example")
rule(r".", r"outbox|dead[- ]letter|\bDLQ\b|queue (failure|monitor)", feature="core.outbox", owner="W0", priority="P0",
     tests=["test_retry_backoff_dead_letter_and_single_replay", "test_every_emitted_topic_has_a_handler"])
rule(r".", r"backup|restore|\bRPO\b|\bRTO\b|PITR|snapshot", feature="ops.backup", owner="OPS", priority="P0", hint=P,
     evidence="docs/evidence/drill-backup-restore.log (local drill PASS); PITR/RPO pending staging")
rule(r".", r"rollback", feature="ops.deploy", owner="OPS", priority="P0", hint=P,
     evidence="docs/evidence/drill-rollback.log (mechanism rehearsal)")
rule(r".", r"p95|latency|concurrent normal sessions|benchmark", feature="ops.performance", owner="OPS", priority="P1",
     hint=P, evidence="docs/evidence/LOAD-SUMMARY.md", blocker="p95<500ms not met on shared sandbox; staging rerun needed")
rule(r".", r"accessib|wcag|screen[- ]reader|keyboard|contrast", feature="ui.design", owner="W6", priority="P0",
     tests=E2E_AXE)

# ===== External providers -> blocked until Manima approval + credentials ===============================
PROVIDER_BLOCKER = "External provider access/approval required before live use (V4-01, V4-40); sandbox/adapter only"
rule(r".", r"\blive (class|meeting)|video meeting|zoom|meet link", feature="lms.live", owner="W3", hint="blocked",
     blocker=PROVIDER_BLOCKER, tests=["test_provider_gated_adapters"])
rule(r".", r"biometric|\bGPS\b|rfid", feature="campus.gps", owner="W4", hint="blocked", blocker=PROVIDER_BLOCKER,
     tests=["test_gps_requires_its_own_entitlement"])
rule(r".", r"digital[- ]signature|e-?sign|digilocker|government (api|portal)|\bAPAAR\b|\bABC\b id",
     feature="integration.gov", owner="W5", hint="blocked", blocker=PROVIDER_BLOCKER)
rule(r".", r"lender|lending|nbfc|\bcredit\b.*(partner|disburs)|disbursement|mandate|e-?nach|autopay",
     feature="finance.credit", owner="W1", hint="blocked", blocker=PROVIDER_BLOCKER, tests=["test_credit_and_mandates_gated"])
rule(r".", r"whatsapp|\bSMS\b|email provider", feature="connect.whatsapp", owner="W3", hint="blocked",
     blocker="Messaging provider (WhatsApp BSP/SMS/email) credentials + Manima approval; sandbox pipeline tested",
     tests=["test_delivery_pipeline_and_signed_callback"])
rule(r".", r"\bOCR\b", feature="migration.ocr", owner="W5", hint="blocked", blocker=PROVIDER_BLOCKER)
rule(r".", r"razorpay|payment gateway|gateway|\bPG\b", feature="finance.pay", owner="W1", priority="P0",
     hint="blocked", blocker="Razorpay sandbox credentials pending; signature contract tested with fixtures",
     tests=["test_razorpay_signature_contract"])

# ===== Section defaults (V4) =============================================================================
SEC = {
    "01": ("core.tenancy", "W0", "P0", P), "02": ("ui.design", "W6", "P0", P), "03": ("ui.shell", "W6", "P0", P),
    "04": ("platform.control_centre", "W0", "P0", P), "05": ("saas.subscription", "W0", "P0", P),
    "06": ("admissions.crm", "W2", "P0", P), "07": ("student.master", "W2", "P0", P),
    "08": ("academics.attendance", "W2", "P1", P), "09": ("academics.exams", "W2", "P1", P),
    "10": ("lms.core", "W3", "P1", P), "11": ("finance.fees", "W1", "P0", P), "12": ("finance.ledger", "W1", "P0", P),
    "13": ("documents.receipts", "W1", "P0", P), "14": ("people.hr", "W4", "P1", P),
    "15": ("campus.transport", "W4", "P1", P), "16": ("campus.library", "W4", "P1", P),
    "17": ("campus.facilities", "W4", "P1", P), "18": ("career.placements", "W4", "P1", P),
    "19": ("compliance.reporting", "W2", "P3", P), "20": ("studio.forms", "W5", "P2", P),
    "21": ("studio.workflow", "W5", "P2", P), "22": ("studio.reports", "W5", "P2", P),
    "23": ("connect.hub", "W3", "P1", P), "24": ("migration.core", "W5", "P0", P),
    "25": ("mobile.native", "W6", "P3", P), "26": ("ops.architecture", "W0", "P0", P), "27": ("data.model", "W0", "P0", P),
    "28": ("data.model", "W1", "P0", P), "29": ("api.contract", "W0", "P0", P), "30": ("core.rbac", "W0", "P0", P),
    "31": ("registry.features", "W0", "P0", P), "32": ("registry.features", "W0", "P0", P),
    "33": ("ui.screens", "W6", "P0", P), "34": ("security", "W0", "P0", P), "35": ("ops.infra", "OPS", "P0", P),
    "36": ("qa.strategy", "QA", "P0", P), "37": ("delivery.roadmap", "PM", "P0", P), "38": ("delivery.artifacts", "PM", "P0", P),
    "39": ("delivery.protocol", "PM", "P0", P), "40": ("(owner decisions)", "Manima", "P0", P),
}

# Section-specific evidence rules (more specific than defaults; tests that genuinely exercise the sentence)
S = [
    (r"^V4-04\.", r"toggle|grant|entitlement|enable|disable|preview|approv|dependen|core", ENT),
    (r"^V4-04\.", r"precedence|override|stale|version", ["test_stale_version_rejected", "test_enable_commit_audit_and_capabilities"]),
    (r"^V4-05\.", r"invoice|billing|grace|suspend|renew", ["test_saas_billing_webhook_verifies_signature",
                                                             "test_outbox_dispatch_and_billing_lifecycle_jobs_run_as_runtime_role"]),
    (r"^V4-06\.", r"seat|capacity|reservation|waitlist", ["test_t03_concurrent_last_seat_exactly_one_succeeds"]),
    (r"^V4-06\.", r"offer|accept|decline|convert|enrol", ["test_offer_approval_decline_release_and_idempotent_conversion"]),
    (r"^V4-06\.", r"application|draft|resume|public|website", ["test_public_application_draft_resume_submit_and_fee_event"]),
    (r"^V4-06\.", r"lead|enquir|dedup|counsellor", ["test_counsellor_cannot_approve_offers_and_leads_dedupe"]),
    (r"^V4-07\.", r"rollover|promot|preview|exception", ["test_rollover_preview_exception_approve_execute_rerun"]),
    (r"^V4-07\.", r"lock|correction", ["test_locked_year_rejects_edits", "test_correction_requires_other_approver_and_version"]),
    (r"^V4-08\.", r"timetable|solver|infeasib|constraint|optimi", ["test_timetable_solver_publish_versions_and_infeasibility",
                                                                  "test_solver_valid_deterministic_and_respects_constraints"]),
    (r"^V4-08\.", r"offline|sync", ["test_offline_sync_idempotent_and_version_conflict"]),
    (r"^V4-08\.", r"device|biometric", ["test_device_events_deduped_and_never_overwrite_manual"]),
    (r"^V4-08\.", r"leave", ["test_leave_approval_flags_absences_without_overwriting"]),
    (r"^V4-08\.", r"attendance|correction", ["test_teacher_takes_attendance_only_for_assigned_section",
                                             "test_correction_requires_other_approver_and_version"]),
    (r"^V4-09\.", r"question|vault|paper|confidential", ["test_vault_author_reviewer_separation_and_access_log"]),
    (r"^V4-09\.", r"revaluation", ["test_revaluation_creates_new_result_version_and_append_only"]),
    (r"^V4-09\.", r"marks|moderation|publish|result|rank", ["test_marks_scope_versioning_release_and_ranking",
                                                            "test_guardian_notification_and_results_embargo"]),
    (r"^V4-09\.", r"grade|sgpa|cgpa|credit", RULES),
    (r"^V4-10\.", r"autosave|attempt|quiz", ["test_simultaneous_autosave_conflict_and_attempt_limit",
                                             "test_30_parallel_quiz_submissions"]),
    (r"^V4-10\.", r"accommodat|extra time", ["test_extra_time_accommodation"]),
    (r"^V4-10\.", r"grade sync|gradebook|certificate", ["test_certificate_and_grade_sync_outbox_idempotent"]),
    (r"^V4-10\.", r"offline|download", ["test_offline_entitlement_expiry_and_revocation"]),
    (r"^V4-10\.", r"discussion|moderat", ["test_discussion_moderation"]),
    (r"^V4-10\.", r"course|version|publish|roster", ["test_course_version_workflow_and_roster"]),
    (r"^V4-10\.", r"late|penalt", ["test_late_policy_reject_and_penalty"]),
    (r"^V4-11\.", r"flex|instal", ["test_flex_plan_spec_example"]),
    (r"^V4-11\.", r"concession|discount|scholarship|quotation", ["test_concession_maker_checker_and_quotation_expiry"]),
    (r"^V4-11\.", r"refund", ["test_refund_cap_and_maker_checker", "test_t05_partial_refund_before_settlement"]),
    (r"^V4-11\.", r"cash|cheque|split|shift|counter|bounce", ["test_split_tender_shift_and_cheque_bounce"]),
    (r"^V4-11\.", r"settlement|reconcil|variance|suspense", ["test_settlement_dedupe_variance_and_bank_suspense"]),
    (r"^V4-11\.", r"disable|entitlement", ["test_t02_disable_pay_blocks_new_orders_keeps_callbacks_and_refunds"]),
    (r"^V4-12\.", r"journal|balanc|double[- ]entry|ledger", ["test_unbalanced_journal_rejected_and_lines_append_only"]),
    (r"^V4-12\.", r"close|reopen|period", ["test_period_close_and_reopen_needs_second_person"]),
    (r"^V4-12\.", r"procure|purchase|vendor|requisition", ["test_procurement_requester_cannot_approve"]),
    (r"^V4-13\.", r"template|version", ["test_new_template_does_not_change_old_receipt"]),
    (r"^V4-13\.", r"reprint|copy|duplicate|immutable|print", ["test_reprint_marked_copy_and_receipt_immutable"]),
    (r"^V4-13\.", r"deliver|retry|fail", ["test_delivery_failure_never_touches_payment"]),
    (r"^V4-13\.", r"verif|qr|token", ["test_guardian_receipt_access_only_own_child_and_verify"]),
    (r"^V4-13\.", r"certificate|document|revoke|bulk|batch", ["test_document_issue_approval_revoke_and_bulk_retry"]),
    (r"^V4-14\.", r"salary|payroll|confidential", ["test_payroll_run_lifecycle", "test_salary_is_confidential_and_access_logged"]),
    (r"^V4-14\.", r"exit|separation|offboard", ["test_exit_revokes_sessions"]),
    (r"^V4-14\.", r"expense|claim|reimburs", ["test_expense_self_approval_blocked"]),
    (r"^V4-15\.", r"transport|route|bus|boarding|stop", ["test_transport_capacity_and_boarding_dedupe",
                                                         "test_parent_sees_only_own_child_bus"]),
    (r"^V4-15\.", r"pickup|gate|visitor", ["test_revoked_or_expired_pickup_never_accepted"]),
    (r"^V4-15\.", r"medical|clinic|health|counsel", ["test_clinic_records_isolated_to_clinic_role"]),
    (r"^V4-16\.", r"library|issue|copy|reserv", ["test_concurrent_issue_of_same_copy_one_success"]),
    (r"^V4-16\.", r"hostel|bed|room", ["test_concurrent_bed_allocation_no_double_booking"]),
    (r"^V4-16\.", r"procure|purchase|requisition", ["test_procurement_requester_cannot_approve"]),
    (r"^V4-17\.", r"booking|facilit", ["test_facility_double_booking_fails"]),
    (r"^V4-17\.", r"ticket|support|helpdesk", ["test_sensitive_ticket_visibility_and_poll"]),
    (r"^V4-18\.", r"obe|outcome|attainment", ["test_obe_attainment_matches_stored_formula", "test_obe_sample_calculation"]),
    (r"^V4-18\.", r"placement|consent|offer|career|drive", ["test_consent_apply_revoke_and_single_offer"]),
    (r"^V4-18\.", r"research|ethic", ["test_research_restricted_and_no_self_ethics_approval"]),
    (r"^V4-18\.", r"credit|sgpa|cgpa", ["test_sgpa_credit_weighted_rounding_half_up_and_cgpa"]),
    (r"^V4-19\.", r"report|export|lineage|missing", ["test_regulatory_export_missing_fields_lineage_no_submission"]),
    (r"^V4-20\.", r"custom field", ["test_custom_fields_student_validation"]),
    (r"^V4-20\.", r"form|captcha|public|hidden|expression|version", ["test_public_form_captcha_idempotency_xss_and_hidden_fields",
                                                                     "test_form_schema_validation_rejects_bad_expressions"]),
    (r"^V4-21\.", r"automation|recurs|loop|http|trigger", ["test_automation_dedupe_recursion_stop_and_no_http",
                                                           "test_automation_feature_recheck_at_execution"]),
    (r"^V4-21\.", r"delegat|sla|escalat", ["test_delegation_with_expiry_and_sla_escalation",
                                            "test_sla_sweep_escalates_only_entitled_tenants_and_is_idempotent"]),
    (r"^V4-21\.", r"version|pinned|graph|publish|validat", ["test_graph_validation_and_publishing",
                                                             "test_version_pinned_and_feature_disabled_mid_run"]),
    (r"^V4-21\.", r"leave|example|principal", ["test_school_a_single_level_leave", "test_school_b_principal_only_when_days_over_3"]),
    (r"^V4-21\.", r"approv|reject|self", ["test_rejection_concurrency_idempotency_and_cancel"]),
    (r"^V4-22\.", r"website|publish|rollback", ["test_website_publish_rollback_and_public"]),
    (r"^V4-22\.", r"dashboard|saved|schedul", ["test_saved_report_versions_schedule_and_dashboard"]),
    (r"^V4-22\.", r"report|scope|export|catalog", ["test_report_catalog_scope_injection_and_export_rules"]),
    (r"^V4-23\.", r"kokila|\bai\b", ["test_kokila_disabled_by_default", "test_kokila_tools_scoping_and_answers",
                                     "test_kokila_refuses_forbidden_actions"]),
    (r"^V4-23\.", r"bulk|approv|consent|marketing", ["test_bulk_send_needs_different_approver_and_marketing_consent"]),
    (r"^V4-23\.", r"notice|audience|circular", ["test_notice_audience_and_expiry"]),
    (r"^V4-23\.", r"ticket|helpdesk|poll", ["test_sensitive_ticket_visibility_and_poll"]),
    (r"^V4-24\.", r"permission|role", ["test_migration_permissions"]),
    (r"^V4-24\.", r"cancel|batch|bad|reject", ["test_cancel_at_batch_boundary_and_bad_inputs"]),
    (r"^V4-24\.", r"xlsx|json|college|guardian", ["test_college_xlsx_and_guardian_json"]),
    (r"^V4-24\.", r"money|amount|date|transform|cleans", ["test_money_and_date_transforms"]),
    (r"^V4-24\.", r"dry run|delta|cutover|retry|reconcil|duplicate|map|stag|interrupt",
     ["test_school_csv_full_lifecycle_with_interrupt_delta_and_cutover"]),
    (r"^V4-24\.", r"notification|suppress|migration mode", ["test_migration_mode_and_preferences_suppress"]),
    (r"^V4-25\.", r"offline|sync|conflict", ["test_offline_sync_idempotent_and_version_conflict"]),
    (r"^V4-25\.", r"bearer|token|mobile", ["test_bearer_token_for_mobile"]),
    (r"^V4-29\.", r"idempot", ["test_order_requires_idempotency_key_and_replays", "test_offline_sync_idempotent_and_version_conflict"]),
    (r"^V4-29\.", r"version|etag|if-match|conflict", ["test_stale_version_conflict"]),
    (r"^V4-29\.", r"sort|allowlist", ["test_invalid_sort_field_rejected"]),
    (r"^V4-29\.", r"error|request id", ["test_validation_error_shape_has_no_internals"]),
    (r"^V4-30\.", r"separation|self[- ]approv|maker|checker|different", ["test_refund_cap_and_maker_checker",
                                                                         "test_sensitive_change_needs_different_approver",
                                                                         "test_expense_self_approval_blocked"]),
    (r"^V4-30\.", r"platform|manima", ["test_platform_role_separation", "test_tenant_user_cannot_use_platform_api_and_vice_versa"]),
    (r"^V4-30\.", r"role|permission|scope", ["test_role_without_permission_denied", "test_faculty_limited_to_assigned_sections"]),
    (r"^V4-3[12]\.", r"dependen|cycle|dag", ["test_cycle_detection", "test_gps_blocked_without_transport_and_core_protected"]),
    (r"^V4-3[12]\.", r"core|protected", ["test_gps_blocked_without_transport_and_core_protected"]),
    (r"^V4-3[12]\.", r"edition", ["test_edition_compatibility"]),
    (r"^V4-3[12]\.", r"runtime|recheck|job|worker", ["test_automation_feature_recheck_at_execution",
                                                       "test_background_job_context_per_tenant"]),
    (r"^V4-3[12]\.", r"audit|request|grant", ["test_enable_commit_audit_and_capabilities", "test_tenant_admin_can_request_not_grant"]),
    (r"^V4-33\.", r"nav|route|deep link|denied", E2E_NAV + E2E_MODULES),
    (r"^V4-02\.", r"yellow|navy|token|palette|school/college|name", ["home offers the School/College choice"]),
]
for ids, txt, tests in S:
    rule(ids, txt, tests=tests)

# Deliverable / process rows with concrete artefacts in the repo
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"compose|docker", feature="ops.compose", owner="OPS", hint=P, evidence="docker-compose.yml; CI compose job")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"terraform|iac", feature="ops.iac", owner="OPS", hint=P, evidence="infra/terraform; CI terraform validate")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"openapi|schema diff", feature="api.contract", owner="W0", hint=P, evidence="docs/openapi/openapi.json; CI drift check")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"seed|school a|school b|college c|fictional", feature="ops.seed", owner="W0", hint=P,
     tests=E2E_NAV + ["test_edition_compatibility"])
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"migration (job|upgrade)|alembic", feature="ops.migrations", owner="W0", hint=P,
     evidence="CI alembic upgrade/downgrade round trip")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"traceab", feature="qa.traceability", owner="QA", hint=P, evidence="docs/traceability.csv")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"runbook|training|documentation|guide|erd|matrix|inventor|report",
     feature="docs", owner="PM", hint="planned", blocker="")
rule(r"^V4-3[589]\.|^A-(15|23|34)\.", r"sign[- ]off|review|approv|uat", feature="delivery.signoff", owner="Manima",
     hint="blocked", blocker="Manima reviewer sign-off (SEC-17) / UAT pending")

for k, (feat, owner, prio, hint) in SEC.items():
    rule(rf"^V4-{k}\.", feature=feat, owner=owner, priority=prio, hint=hint)

# ===== Appendix A (retained V3) page defaults ============================================================
APPX = {
    "01": ("delivery.protocol", "PM", "P0"), "02": ("core.tenancy", "W0", "P0"), "03": ("admissions.crm", "W2", "P0"),
    "04": ("people.hr", "W4", "P1"), "05": ("connect.hub", "W3", "P1"), "06": ("finance.fees", "W1", "P0"),
    "07": ("finance.pay", "W1", "P0"), "08": ("finance.flex", "W1", "P0"), "09": ("finance.ledger", "W1", "P0"),
    "10": ("data.model", "W0", "P0"), "11": ("api.contract", "W0", "P0"), "12": ("ui.shell", "W6", "P0"),
    "13": ("security", "W0", "P0"), "14": ("qa.strategy", "QA", "P0"), "15": ("delivery.roadmap", "PM", "P0"),
    "16": ("delivery.protocol", "PM", "P0"), "17": ("(research appendix)", "PM", "P3"),
    "18": ("documents.receipts", "W1", "P0"), "19": ("documents.receipts", "W1", "P0"), "20": ("documents.receipts", "W1", "P0"),
    "21": ("finance.fees", "W1", "P0"), "22": ("documents.studio", "W1", "P0"), "23": ("documents.receipts", "W1", "P0"),
    "24": ("platform.control_centre", "W0", "P0"), "25": ("registry.features", "W0", "P0"),
    "26": ("platform.control_centre", "W0", "P0"), "27": ("platform.control_centre", "W0", "P0"),
    "28": ("lms.core", "W3", "P1"), "29": ("lms.quiz", "W3", "P1"), "30": ("lms.core", "W3", "P1"),
    "31": ("migration.core", "W5", "P0"), "32": ("migration.core", "W5", "P0"), "33": ("migration.core", "W5", "P0"),
    "34": ("delivery.protocol", "PM", "P0"),
}
AS = [
    (r"^A-0[67]\.|^A-21\.", r"refund", ["test_refund_cap_and_maker_checker"]),
    (r"^A-0[67]\.|^A-21\.", r"concession|discount|waiver", ["test_concession_maker_checker_and_quotation_expiry"]),
    (r"^A-0[67]\.|^A-21\.", r"cheque|cash|split|counter|shift", ["test_split_tender_shift_and_cheque_bounce"]),
    (r"^A-0[67]\.|^A-21\.", r"order|idempot|duplicate", ["test_order_requires_idempotency_key_and_replays",
                                                          "test_duplicate_and_concurrent_deliveries_post_once"]),
    (r"^A-0[67]\.|^A-21\.", r"amount|mismatch|currency", ["test_amount_or_currency_mismatch_is_flagged"]),
    (r"^A-0[6-9]\.|^A-21\.", r"journal|ledger|balanc|double", ["test_unbalanced_journal_rejected_and_lines_append_only"]),
    (r"^A-08\.", r"flex|instal", ["test_flex_plan_spec_example"]),
    (r"^A-09\.", r"settlement|reconcil|variance|suspense", ["test_settlement_dedupe_variance_and_bank_suspense"]),
    (r"^A-09\.", r"close|period", ["test_period_close_and_reopen_needs_second_person"]),
    (r"^A-09\.", r"maker|checker|approv", ["test_refund_cap_and_maker_checker"]),
    (r"^A-1[89]\.|^A-2[03]\.", r"template|version|designer|layout", ["test_new_template_does_not_change_old_receipt"]),
    (r"^A-1[89]\.|^A-2[03]\.", r"reprint|copy|duplicate|immutable|print|correct|revers|cancel",
     ["test_reprint_marked_copy_and_receipt_immutable"]),
    (r"^A-1[89]\.|^A-2[03]\.", r"verif|qr|token|parent", ["test_guardian_receipt_access_only_own_child_and_verify"]),
    (r"^A-1[89]\.|^A-2[03]\.", r"deliver|fail|retry", ["test_delivery_failure_never_touches_payment"]),
    (r"^A-1[89]\.|^A-2[03]\.", r"atomic|issu|number|serial", ["test_duplicate_and_concurrent_deliveries_post_once"]),
    (r"^A-22\.", r"issue|approv|revoke|batch|bulk|correct", ["test_document_issue_approval_revoke_and_bulk_retry"]),
    (r"^A-2[4-7]\.", r"toggle|enable|disable|grant|preview|bulk|approv", ENT),
    (r"^A-2[4-7]\.", r"dependen|graph|cycle", ["test_cycle_detection"]),
    (r"^A-2[4-7]\.", r"edition", ["test_edition_compatibility"]),
    (r"^A-2[4-7]\.", r"history|preserve|retain", ["test_disable_and_reenable_transport_preserves_history",
                                                   "test_t02_disable_pay_blocks_new_orders_keeps_callbacks_and_refunds"]),
    (r"^A-2[4-7]\.", r"resolv|cache|version|stale", ["test_stale_version_rejected"]),
    (r"^A-2[4-7]\.", r"enforce|api|job|worker", ["test_lms_disabled_denies_new_actions", "test_automation_feature_recheck_at_execution"]),
    (r"^A-2[89]\.|^A-30\.", r"quiz|attempt|autosave", ["test_simultaneous_autosave_conflict_and_attempt_limit",
                                                       "test_30_parallel_quiz_submissions"]),
    (r"^A-2[89]\.|^A-30\.", r"gradebook|grade|certificat", ["test_certificate_and_grade_sync_outbox_idempotent"]),
    (r"^A-2[89]\.|^A-30\.", r"course|author|version|publish|enrol|roster", ["test_course_version_workflow_and_roster"]),
    (r"^A-2[89]\.|^A-30\.", r"assignment|submission|late", ["test_late_policy_reject_and_penalty", "test_forbidden_submission_uploads"]),
    (r"^A-2[89]\.|^A-30\.", r"discussion|forum|collaborat", ["test_discussion_moderation"]),
    (r"^A-2[89]\.|^A-30\.", r"accommodat|accessib|extra time", ["test_extra_time_accommodation"]),
    (r"^A-2[89]\.|^A-30\.", r"guardian|parent", ["test_guardian_summary_scope_and_adult_privacy"]),
    (r"^A-2[89]\.|^A-30\.", r"\blti\b|scorm|xapi|interop", ["test_provider_gated_adapters"]),
    (r"^A-3[1-3]\.", r"permission|role", ["test_migration_permissions"]),
    (r"^A-3[1-3]\.", r"xlsx|json", ["test_college_xlsx_and_guardian_json"]),
    (r"^A-3[1-3]\.", r"cancel|batch|reject|invalid", ["test_cancel_at_batch_boundary_and_bad_inputs"]),
    (r"^A-3[1-3]\.", r"amount|money|date", ["test_money_and_date_transforms"]),
    (r"^A-3[1-3]\.", r"dry run|delta|cutover|duplicate|reconcil|map|stag|rollback|retry|csv",
     ["test_school_csv_full_lifecycle_with_interrupt_delta_and_cutover"]),
    (r"^A-3[1-3]\.", r"notification|suppress", ["test_migration_mode_and_preferences_suppress"]),
    (r"^A-03\.", r"lead|enquir|dedup", ["test_counsellor_cannot_approve_offers_and_leads_dedupe"]),
    (r"^A-03\.", r"attendance|correction", ["test_correction_requires_other_approver_and_version"]),
    (r"^A-03\.", r"timetable|conflict", ["test_timetable_solver_publish_versions_and_infeasibility"]),
    (r"^A-03\.", r"sgpa|cgpa|credit|grading", RULES),
    (r"^A-03\.", r"revaluation|moderation|publication", ["test_revaluation_creates_new_result_version_and_append_only",
                                                         "test_marks_scope_versioning_release_and_ranking"]),
    (r"^A-03\.", r"certificate|transcript|revocation|verification", ["test_document_issue_approval_revoke_and_bulk_retry"]),
    (r"^A-05\.", r"kokila|\bai\b", ["test_kokila_refuses_forbidden_actions", "test_kokila_tools_scoping_and_answers"]),
    (r"^A-05\.", r"notice|announcement", ["test_notice_audience_and_expiry"]),
    (r"^A-04\.", r"payroll|salary", ["test_payroll_run_lifecycle"]),
    (r"^A-04\.", r"library", ["test_concurrent_issue_of_same_copy_one_success"]),
    (r"^A-04\.", r"hostel", ["test_concurrent_bed_allocation_no_double_booking"]),
    (r"^A-04\.", r"transport", ["test_transport_capacity_and_boarding_dedupe"]),
    (r"^A-04\.", r"placement", ["test_consent_apply_revoke_and_single_offer"]),
    (r"^A-04\.", r"pickup|gate|visitor|medical", ["test_revoked_or_expired_pickup_never_accepted",
                                                  "test_clinic_records_isolated_to_clinic_role"]),
]
for ids, txt, tests in AS:
    rule(ids, txt, tests=tests)
for k, (feat, owner, prio) in APPX.items():
    rule(rf"^A-{k}\.", feature=feat, owner=owner, priority=prio, hint=P)
