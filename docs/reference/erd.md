# Entity relationship diagram (generated)

Generated from SQLAlchemy metadata by `scripts/docs/generate.py`: 313 tables. Every tenant-owned table carries `tenant_id` and is protected by PostgreSQL RLS (see SEC-01 tests). One diagram per domain; cross-domain foreign keys are listed under each diagram.

## academics

```mermaid
erDiagram
    academic_year {
        VARCHAR code
        DATE start_date
        DATE end_date
        VARCHAR status
        DATE reopen_until
        TEXT reopen_reason
        JSON reopen_scope
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    affiliating_university {
        VARCHAR code
        VARCHAR name
        VARCHAR affiliation_no
        DATE affiliated_since
        DATE valid_until
        VARCHAR contact
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_correction {
        UUID record_id FK
        VARCHAR requested_status
        TEXT reason
        UUID evidence_file_id FK
        BIGINT base_version
        VARCHAR status
        UUID decided_by
        TEXT decision_reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_record ||--o{ attendance_correction : "record_id"
    attendance_device {
        VARCHAR code
        VARCHAR name
        VARCHAR key_hash
        BOOLEAN active
        DATETIME last_seen_at
        DATETIME revoked_at
        UUID revoked_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_device_event {
        VARCHAR device_id
        VARCHAR external_event_id
        VARCHAR subject_ref
        UUID student_id FK
        DATETIME occurred_at
        BOOLEAN mapped
        VARCHAR outcome
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_device_map {
        VARCHAR subject_ref
        UUID student_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_event {
        UUID session_id FK
        UUID student_id FK
        VARCHAR from_status
        VARCHAR to_status
        VARCHAR source
        TEXT reason
        VARCHAR op_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_session ||--o{ attendance_event : "session_id"
    attendance_record {
        UUID session_id FK
        UUID student_id FK
        VARCHAR status
        VARCHAR source
        VARCHAR note
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    attendance_session ||--o{ attendance_record : "session_id"
    attendance_session {
        UUID section_id FK
        DATE on_date
        BIGINT period
        UUID subject_id FK
        VARCHAR kind
        UUID taken_by FK
        VARCHAR status
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section ||--o{ attendance_session : "section_id"
    subject ||--o{ attendance_session : "subject_id"
    course_registration {
        UUID student_id FK
        UUID subject_id FK
        UUID academic_year_id FK
        BIGINT semester
        VARCHAR status
        BIGINT attempt
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ course_registration : "academic_year_id"
    subject ||--o{ course_registration : "subject_id"
    credit_transfer {
        UUID student_id FK
        VARCHAR source_institution
        VARCHAR source_course
        UUID equivalent_subject_id FK
        BIGINT credits
        UUID evidence_file_id
        VARCHAR status
        UUID decided_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    subject ||--o{ credit_transfer : "equivalent_subject_id"
    department {
        VARCHAR code
        VARCHAR name
        UUID campus_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    diary_ack {
        UUID entry_id FK
        UUID student_id FK
        UUID user_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    diary_entry ||--o{ diary_ack : "entry_id"
    diary_entry {
        UUID section_id FK
        UUID subject_id FK
        VARCHAR kind
        VARCHAR title
        TEXT body
        DATE due_date
        BOOLEAN requires_ack
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section ||--o{ diary_entry : "section_id"
    subject ||--o{ diary_entry : "subject_id"
    enrollment {
        UUID student_id FK
        UUID academic_year_id FK
        UUID section_id FK
        VARCHAR roll_no
        VARCHAR status
        VARCHAR outcome
        VARCHAR source
        UUID rollover_run_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ enrollment : "academic_year_id"
    section ||--o{ enrollment : "section_id"
    faculty_block {
        UUID user_id FK
        BIGINT day
        BIGINT period
        VARCHAR reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    grade {
        VARCHAR code
        VARCHAR name
        BIGINT ordinal
        VARCHAR board
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lesson_plan {
        UUID section_id FK
        UUID subject_id FK
        UUID teacher_user_id FK
        DATE plan_date
        BIGINT period
        VARCHAR topic
        TEXT objectives
        TEXT activities
        TEXT resources
        TEXT homework
        VARCHAR status
        UUID reviewer_user_id FK
        VARCHAR review_note
        DATETIME reviewed_at
        VARCHAR delivered_note
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section ||--o{ lesson_plan : "section_id"
    subject ||--o{ lesson_plan : "subject_id"
    program {
        UUID department_id FK
        VARCHAR code
        VARCHAR name
        VARCHAR degree
        BIGINT semesters
        BIGINT credits_required
        VARCHAR scheme_version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    department ||--o{ program : "department_id"
    program_affiliation {
        UUID program_id FK
        UUID university_id FK
        BIGINT approved_intake
        VARCHAR approval_ref
        DATE valid_from
        DATE valid_until
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    program ||--o{ program_affiliation : "program_id"
    affiliating_university ||--o{ program_affiliation : "university_id"
    ptm_slot {
        UUID teacher_user_id FK
        UUID section_id FK
        DATETIME starts_at
        DATETIME ends_at
        UUID booked_student_id FK
        UUID booked_by
        TEXT confidential_notes
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section ||--o{ ptm_slot : "section_id"
    qr_attendance_window {
        UUID section_id FK
        DATE on_date
        BIGINT period
        UUID subject_id FK
        UUID opened_by FK
        DATETIME closes_at
        VARCHAR secret
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section ||--o{ qr_attendance_window : "section_id"
    subject ||--o{ qr_attendance_window : "subject_id"
    rollover_run {
        UUID from_year_id FK
        UUID to_year_id FK
        VARCHAR status
        JSON preview
        JSON exceptions
        JSON section_map
        UUID approved_by
        BIGINT executed_count
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ rollover_run : "from_year_id"
    academic_year ||--o{ rollover_run : "to_year_id"
    room {
        UUID campus_id FK
        VARCHAR code
        BIGINT capacity
        VARCHAR kind
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    section {
        UUID academic_year_id FK
        UUID campus_id FK
        UUID grade_id FK
        UUID program_id FK
        BIGINT semester
        VARCHAR name
        BIGINT capacity
        UUID class_teacher_user_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ section : "academic_year_id"
    grade ||--o{ section : "grade_id"
    program ||--o{ section : "program_id"
    student_leave_request {
        UUID student_id FK
        DATE from_date
        DATE to_date
        BIGINT days
        TEXT reason
        UUID evidence_file_id FK
        BOOLEAN requires_principal
        VARCHAR status
        UUID teacher_decision_by
        UUID principal_decision_by
        TEXT decision_reason
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    subject {
        VARCHAR code
        VARCHAR name
        UUID grade_id FK
        UUID program_id FK
        BIGINT semester
        BIGINT credits
        VARCHAR kind
        BIGINT elective_capacity
        JSON prerequisites
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    grade ||--o{ subject : "grade_id"
    program ||--o{ subject : "program_id"
    substitution_request {
        UUID slot_id FK
        DATE on_date
        UUID absent_user_id FK
        UUID substitute_user_id FK
        JSON candidates
        VARCHAR status
        UUID approved_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    timetable_slot ||--o{ substitution_request : "slot_id"
    teaching_assignment {
        UUID academic_year_id FK
        UUID user_id FK
        UUID section_id FK
        UUID subject_id FK
        BIGINT periods_per_week
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ teaching_assignment : "academic_year_id"
    section ||--o{ teaching_assignment : "section_id"
    subject ||--o{ teaching_assignment : "subject_id"
    term {
        UUID academic_year_id FK
        VARCHAR name
        DATE start_date
        DATE end_date
        BOOLEAN locked
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ term : "academic_year_id"
    timetable_slot {
        UUID version_id FK
        UUID section_id FK
        UUID subject_id FK
        UUID user_id FK
        UUID room_id FK
        BIGINT day
        BIGINT period
        BIGINT duration
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    room ||--o{ timetable_slot : "room_id"
    section ||--o{ timetable_slot : "section_id"
    subject ||--o{ timetable_slot : "subject_id"
    timetable_version ||--o{ timetable_slot : "version_id"
    timetable_version {
        UUID academic_year_id FK
        BIGINT version_no
        VARCHAR status
        BIGINT days
        BIGINT periods_per_day
        VARCHAR generator
        JSON infeasibility
        BIGINT soft_score
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ timetable_version : "academic_year_id"
    university_registration {
        UUID student_id FK
        UUID university_id FK
        VARCHAR registration_no
        DATE registered_on
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    affiliating_university ||--o{ university_registration : "university_id"
    year_reopen_request {
        UUID academic_year_id FK
        JSON scope
        BIGINT days
        TEXT reason
        UUID approver_user_id FK
        VARCHAR status
        DATETIME decided_at
        DATE reopen_until
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    academic_year ||--o{ year_reopen_request : "academic_year_id"
```

Cross-domain references: `attendance_correction.evidence_file_id` → `stored_file`, `attendance_device_event.student_id` → `student`, `attendance_device_map.student_id` → `student`, `attendance_event.student_id` → `student`, `attendance_record.student_id` → `student`, `attendance_session.taken_by` → `app_user`, `course_registration.student_id` → `student`, `credit_transfer.student_id` → `student`, `department.campus_id` → `campus`, `diary_ack.student_id` → `student`, `diary_ack.user_id` → `app_user`, `enrollment.student_id` → `student`, `faculty_block.user_id` → `app_user`, `lesson_plan.reviewer_user_id` → `app_user`, `lesson_plan.teacher_user_id` → `app_user`, `ptm_slot.booked_student_id` → `student`, `ptm_slot.teacher_user_id` → `app_user`, `qr_attendance_window.opened_by` → `app_user`, `room.campus_id` → `campus`, `section.campus_id` → `campus`, `section.class_teacher_user_id` → `app_user`, `student_leave_request.evidence_file_id` → `stored_file`, `student_leave_request.student_id` → `student`, `substitution_request.absent_user_id` → `app_user`, `substitution_request.substitute_user_id` → `app_user`, `teaching_assignment.user_id` → `app_user`, `timetable_slot.user_id` → `app_user`, `university_registration.student_id` → `student`, `year_reopen_request.approver_user_id` → `app_user`

## admissions

```mermaid
erDiagram
    adm_application {
        VARCHAR application_no
        VARCHAR public_token_hash
        UUID lead_id FK
        UUID seat_pool_id FK
        UUID campaign_id FK
        VARCHAR applicant_type
        VARCHAR student_first_name
        VARCHAR student_last_name
        VARCHAR student_dob
        VARCHAR contact_email
        VARCHAR contact_phone
        VARCHAR guardian_name
        VARCHAR language
        JSON data
        VARCHAR status
        BIGINT score
        BIGINT version
        DATETIME submitted_at
        UUID student_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_campaign ||--o{ adm_application : "campaign_id"
    adm_lead ||--o{ adm_application : "lead_id"
    adm_seat_pool ||--o{ adm_application : "seat_pool_id"
    adm_application_document {
        UUID application_id FK
        VARCHAR doc_type
        UUID file_id FK
        JSON ocr_suggestions
        VARCHAR ocr_status
        JSON validated_fields
        VARCHAR review_status
        UUID reviewed_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_application ||--o{ adm_application_document : "application_id"
    adm_application_version {
        UUID application_id FK
        BIGINT version_no
        JSON snapshot
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_application ||--o{ adm_application_version : "application_id"
    adm_assessment_slot {
        UUID application_id FK
        VARCHAR kind
        DATETIME scheduled_at
        JSON rubric
        BIGINT score
        UUID assessed_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_application ||--o{ adm_assessment_slot : "application_id"
    adm_campaign {
        VARCHAR code
        VARCHAR name
        VARCHAR channel
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_lead {
        UUID campus_id FK
        VARCHAR source
        UUID campaign_id FK
        VARCHAR contact_name
        VARCHAR contact_phone
        VARCHAR contact_email
        BOOLEAN contact_verified
        VARCHAR student_name
        VARCHAR student_dob
        VARCHAR interested_in
        UUID counsellor_user_id FK
        VARCHAR stage
        TEXT lost_reason
        TEXT waitlist_reason
        BOOLEAN consent_contact
        VARCHAR dedupe_key
        DATETIME next_follow_up
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_campaign ||--o{ adm_lead : "campaign_id"
    adm_lead_activity {
        UUID lead_id FK
        VARCHAR kind
        TEXT note
        DATETIME scheduled_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_lead ||--o{ adm_lead_activity : "lead_id"
    adm_merit_list {
        UUID seat_pool_id FK
        BIGINT version_no
        JSON rules
        JSON ranking
        VARCHAR status
        UUID approved_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_seat_pool ||--o{ adm_merit_list : "seat_pool_id"
    adm_offer {
        UUID application_id FK
        UUID reservation_id FK
        VARCHAR status
        UUID created_by_user
        UUID approved_by
        DATETIME expires_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_application ||--o{ adm_offer : "application_id"
    adm_seat_reservation ||--o{ adm_offer : "reservation_id"
    adm_seat_pool {
        UUID academic_year_id FK
        UUID campus_id FK
        UUID grade_id FK
        UUID program_id FK
        VARCHAR category
        BIGINT capacity
        BIGINT reserved
        BIGINT filled
        BIGINT application_fee_minor
        BIGINT deposit_minor
        VARCHAR currency
        BIGINT rules_version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_seat_reservation {
        UUID seat_pool_id FK
        UUID application_id FK
        VARCHAR status
        DATETIME expires_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    adm_application ||--o{ adm_seat_reservation : "application_id"
    adm_seat_pool ||--o{ adm_seat_reservation : "seat_pool_id"
```

Cross-domain references: `adm_application.student_id` → `student`, `adm_application_document.file_id` → `stored_file`, `adm_lead.campus_id` → `campus`, `adm_lead.counsellor_user_id` → `app_user`, `adm_seat_pool.academic_year_id` → `academic_year`, `adm_seat_pool.campus_id` → `campus`, `adm_seat_pool.grade_id` → `grade`, `adm_seat_pool.program_id` → `program`

## ai

```mermaid
erDiagram
    ai_tool_call_log {
        UUID user_id
        VARCHAR intent
        VARCHAR tool
        VARCHAR outcome
        JSON params
        JSON source_ids
        TEXT question_redacted
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

## billing

```mermaid
erDiagram
    crm_lead {
        VARCHAR institution_name
        VARCHAR institution_type
        BIGINT size_students
        VARCHAR source
        VARCHAR stage
        UUID owner_user_id
        UUID reseller_id
        VARCHAR contact_name
        VARCHAR contact_email
        VARCHAR contact_phone
        VARCHAR city
        TEXT message
        TEXT lost_reason
        BOOLEAN consent_contact
        BOOLEAN verified
        UUID tenant_id
        DATETIME next_follow_up
        JSON activities
        UUID id PK
        DATETIME created_at
    }
    platform_sequence {
        VARCHAR series
        VARCHAR prefix
        BIGINT next_value
        UUID id PK
        DATETIME created_at
    }
    saas_credit_note {
        VARCHAR number
        UUID invoice_id FK
        BIGINT amount_minor
        TEXT reason
        UUID approved_by
        UUID id PK
        DATETIME created_at
    }
    saas_invoice ||--o{ saas_credit_note : "invoice_id"
    saas_invoice {
        VARCHAR number
        UUID tenant_id FK
        UUID subscription_id FK
        DATETIME period_start
        DATETIME period_end
        VARCHAR currency
        BIGINT subtotal_minor
        BIGINT tax_minor
        BIGINT total_minor
        BIGINT paid_minor
        BIGINT credited_minor
        VARCHAR status
        DATETIME due_at
        VARCHAR kind
        UUID id PK
        DATETIME created_at
    }
    saas_invoice_line {
        UUID invoice_id FK
        VARCHAR description
        BIGINT quantity
        BIGINT unit_minor
        BIGINT amount_minor
        UUID id PK
        DATETIME created_at
    }
    saas_invoice ||--o{ saas_invoice_line : "invoice_id"
    saas_ledger_entry {
        VARCHAR journal_ref
        VARCHAR account
        BIGINT debit_minor
        BIGINT credit_minor
        VARCHAR currency
        UUID tenant_id
        VARCHAR memo
        UUID id PK
        DATETIME created_at
    }
    saas_payment {
        UUID invoice_id FK
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR provider_payment_id
        BIGINT amount_minor
        VARCHAR currency
        VARCHAR status
        VARCHAR receipt_number
        UUID id PK
        DATETIME created_at
    }
    saas_invoice ||--o{ saas_payment : "invoice_id"
    saas_provider_event {
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR event_id
        VARCHAR event_type
        JSON payload
        VARCHAR status
        UUID id PK
        DATETIME created_at
    }
    support_case {
        UUID tenant_id FK
        VARCHAR subject
        VARCHAR category
        VARCHAR priority
        VARCHAR status
        DATETIME sla_due_at
        UUID assigned_to
        UUID opened_by
        JSON thread
        UUID id PK
        DATETIME created_at
    }
```

Cross-domain references: `saas_invoice.subscription_id` → `subscription`

## campus

```mermaid
erDiagram
    asset_movement {
        UUID asset_id FK
        VARCHAR kind
        VARCHAR from_location
        VARCHAR to_location
        VARCHAR custodian
        VARCHAR note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fixed_asset ||--o{ asset_movement : "asset_id"
    boarding_event {
        UUID trip_id FK
        UUID student_id FK
        VARCHAR kind
        VARCHAR event_ref
        DATETIME occurred_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    transport_trip ||--o{ boarding_event : "trip_id"
    campus_event {
        VARCHAR title
        DATETIME starts_at
        BIGINT capacity
        BIGINT fee_minor
        VARCHAR currency
        VARCHAR status
        BOOLEAN requires_permission
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    canteen_day_close {
        DATE day
        UUID campus_id FK
        JSON totals
        BIGINT cash_expected_minor
        BIGINT cash_counted_minor
        BIGINT variance_minor
        BIGINT tokens_served
        VARCHAR note
        VARCHAR scope
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    cctv_camera {
        VARCHAR code
        VARCHAR location
        UUID campus_id FK
        VARCHAR area
        VARCHAR recorder
        BIGINT channel
        BIGINT retention_days
        VARCHAR status
        DATETIME last_checked_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    cctv_check {
        UUID camera_id FK
        VARCHAR status
        VARCHAR note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    cctv_camera ||--o{ cctv_check : "camera_id"
    cctv_footage_request {
        JSON camera_ids
        DATETIME from_at
        DATETIME to_at
        VARCHAR purpose
        VARCHAR reason
        VARCHAR status
        UUID decided_by FK
        DATETIME decided_at
        VARCHAR decision_note
        VARCHAR outcome
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    checkup_result {
        UUID checkup_id FK
        UUID student_id FK
        BIGINT height_mm
        BIGINT weight_g
        VARCHAR vision_left
        VARCHAR vision_right
        VARCHAR dental
        VARCHAR hearing
        VARCHAR findings
        VARCHAR referral
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    health_checkup ||--o{ checkup_result : "checkup_id"
    clinic_visit {
        UUID student_id FK
        TEXT complaint
        TEXT first_aid
        TEXT referral
        BOOLEAN guardian_notified
        DATE follow_up_on
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    club {
        VARCHAR kind
        VARCHAR name
        UUID coach_user_id
        BIGINT points
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    club_member {
        UUID club_id FK
        UUID student_id FK
        VARCHAR role
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    club ||--o{ club_member : "club_id"
    counselling_note {
        UUID student_id FK
        UUID counsellor_user_id
        TEXT note
        DATE follow_up_on
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    driver {
        VARCHAR full_name
        VARCHAR licence_last4
        DATE licence_valid_until
        VARCHAR phone
        UUID user_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    event_registration {
        UUID event_id FK
        UUID student_id FK
        VARCHAR status
        BIGINT paid_minor
        VARCHAR consent_status
        UUID consent_by
        DATETIME consent_at
        VARCHAR charge_key
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    campus_event ||--o{ event_registration : "event_id"
    facility_booking {
        UUID resource_id FK
        DATETIME starts_at
        DATETIME ends_at
        VARCHAR purpose
        BIGINT attendees
        VARCHAR status
        UUID series_id
        BIGINT fee_minor
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    facility_resource ||--o{ facility_booking : "resource_id"
    facility_resource {
        UUID campus_id FK
        VARCHAR name
        VARCHAR kind
        BIGINT capacity
        BIGINT buffer_minutes
        BOOLEAN requires_approval
        BIGINT hourly_fee_minor
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fixed_asset {
        VARCHAR tag
        VARCHAR name
        VARCHAR category
        UUID campus_id FK
        VARCHAR location
        VARCHAR custodian
        VARCHAR serial_no
        VARCHAR vendor
        DATE purchase_date
        BIGINT cost_minor
        BIGINT salvage_minor
        BIGINT useful_life_months
        DATE warranty_until
        VARCHAR status
        DATE disposed_on
        VARCHAR disposal_note
        UUID disposal_requested_by FK
        DATETIME disposal_requested_at
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    gate_log {
        VARCHAR kind
        UUID subject_id
        VARCHAR outcome
        VARCHAR reason
        UUID operator_user_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    goods_receipt {
        UUID po_id FK
        JSON lines
        UUID received_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    purchase_order ||--o{ goods_receipt : "po_id"
    gps_ping {
        UUID vehicle_id FK
        BIGINT lat_e6
        BIGINT lng_e6
        DATETIME recorded_at
        VARCHAR source
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vehicle ||--o{ gps_ping : "vehicle_id"
    health_checkup {
        VARCHAR name
        VARCHAR kind
        DATE held_on
        VARCHAR conducted_by
        VARCHAR status
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    hostel_allocation {
        UUID bed_id FK
        UUID student_id FK
        DATE start_date
        BOOLEAN active
        DATETIME checkout_at
        BIGINT deposit_minor
        BIGINT damage_charges_minor
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    hostel_bed ||--o{ hostel_allocation : "bed_id"
    hostel_bed {
        UUID room_id FK
        VARCHAR code
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    hostel_room ||--o{ hostel_bed : "room_id"
    hostel_leave {
        UUID student_id FK
        DATE from_date
        DATE to_date
        TEXT reason
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    hostel_night_attendance {
        UUID student_id FK
        DATE day
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    hostel_room {
        VARCHAR building
        VARCHAR code
        VARCHAR gender_policy
        BOOLEAN accessible
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    inventory_item {
        VARCHAR code
        VARCHAR name
        VARCHAR category
        VARCHAR unit
        BIGINT price_minor
        BIGINT stock_qty
        BIGINT reorder_level
        BOOLEAN allow_negative
        JSON allergens
        BOOLEAN serial_tracked
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lab {
        VARCHAR name
        VARCHAR kind
        UUID campus_id FK
        VARCHAR room
        BIGINT capacity
        VARCHAR in_charge
        VARCHAR safety_note
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lab_booking {
        UUID lab_id FK
        UUID section_id FK
        DATE on_date
        BIGINT start_period
        BIGINT end_period
        VARCHAR purpose
        VARCHAR status
        VARCHAR cancel_reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lab ||--o{ lab_booking : "lab_id"
    lab_item {
        UUID lab_id FK
        VARCHAR name
        VARCHAR kind
        VARCHAR unit
        BIGINT quantity
        BIGINT min_level
        VARCHAR hazard
        VARCHAR asset_tag
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lab ||--o{ lab_item : "lab_id"
    lab_movement {
        UUID item_id FK
        VARCHAR kind
        BIGINT delta
        BIGINT balance
        UUID booking_id FK
        UUID student_id FK
        VARCHAR note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lab_booking ||--o{ lab_movement : "booking_id"
    lab_item ||--o{ lab_movement : "item_id"
    library_book {
        VARCHAR isbn
        VARCHAR title
        VARCHAR author
        VARCHAR publisher
        VARCHAR subject
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    library_copy {
        UUID book_id FK
        UUID campus_id FK
        VARCHAR barcode
        VARCHAR shelf
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    library_book ||--o{ library_copy : "book_id"
    library_loan {
        UUID copy_id FK
        VARCHAR borrower_type
        UUID borrower_id
        DATETIME issued_at
        DATE due_on
        BIGINT renewals
        DATETIME returned_at
        BIGINT fine_minor
        BOOLEAN fine_waived
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    library_copy ||--o{ library_loan : "copy_id"
    library_reservation {
        UUID book_id FK
        VARCHAR borrower_type
        UUID borrower_id
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    library_book ||--o{ library_reservation : "book_id"
    lost_item {
        VARCHAR description
        VARCHAR location
        UUID photo_file_id
        VARCHAR hidden_marks
        VARCHAR status
        VARCHAR claimant_name
        TEXT claim_details
        UUID verified_by
        DATETIME collected_at
        UUID claimed_by
        UUID claim_file_id
        VARCHAR collected_by_name
        UUID handed_over_by
        VARCHAR disposed_reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    maintenance_plan {
        VARCHAR title
        VARCHAR kind
        UUID asset_id FK
        UUID campus_id FK
        VARCHAR location
        BIGINT every_days
        DATE next_due_on
        VARCHAR priority
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fixed_asset ||--o{ maintenance_plan : "asset_id"
    maintenance_ticket {
        UUID campus_id FK
        VARCHAR title
        TEXT description
        VARCHAR location
        VARCHAR priority
        VARCHAR status
        UUID assigned_to
        DATETIME sla_due_at
        BOOLEAN escalated
        BOOLEAN safety_incident
        DATETIME resolved_at
        VARCHAR kind
        UUID asset_id FK
        UUID plan_id FK
        VARCHAR vendor_name
        JSON parts
        BIGINT parts_cost_minor
        VARCHAR resolution_note
        VARCHAR inspection_result
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fixed_asset ||--o{ maintenance_ticket : "asset_id"
    maintenance_plan ||--o{ maintenance_ticket : "plan_id"
    meal_plan {
        VARCHAR code
        VARCHAR name
        VARCHAR meal
        UUID campus_id FK
        BIGINT price_minor
        DATE valid_from
        DATE valid_to
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    meal_subscription {
        UUID plan_id FK
        UUID student_id FK
        VARCHAR status
        VARCHAR charge_key
        DATETIME cancelled_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    meal_plan ||--o{ meal_subscription : "plan_id"
    meal_token {
        UUID subscription_id FK
        UUID student_id FK
        VARCHAR meal
        DATE served_on
        BIGINT token_no
        UUID campus_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    meal_subscription ||--o{ meal_token : "subscription_id"
    medication_authorization {
        UUID student_id FK
        VARCHAR medication
        VARCHAR dosage
        VARCHAR consent_by
        UUID consent_evidence_file_id
        DATE valid_to
        BOOLEAN revoked
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    mess_plan {
        VARCHAR name
        BIGINT monthly_fee_minor
        JSON meals
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    mess_subscription {
        UUID plan_id FK
        UUID student_id FK
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    mess_plan ||--o{ mess_subscription : "plan_id"
    pos_order {
        UUID campus_id FK
        JSON lines
        BIGINT total_minor
        VARCHAR currency
        VARCHAR payment_mode
        VARCHAR status
        UUID student_id FK
        VARCHAR idempotency_key
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    postal_entry {
        VARCHAR ref_no
        VARCHAR direction
        VARCHAR kind
        UUID campus_id FK
        VARCHAR party
        VARCHAR addressee
        VARCHAR carrier
        VARCHAR tracking_no
        VARCHAR note
        VARCHAR status
        VARCHAR handed_to
        DATETIME handed_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    purchase_order {
        VARCHAR number
        UUID request_id FK
        UUID quotation_id FK
        UUID vendor_id FK
        JSON lines
        BIGINT amount_minor
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    purchase_quotation ||--o{ purchase_order : "quotation_id"
    purchase_request ||--o{ purchase_order : "request_id"
    vendor ||--o{ purchase_order : "vendor_id"
    purchase_quotation {
        UUID request_id FK
        UUID vendor_id FK
        BIGINT amount_minor
        JSON lines
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    purchase_request ||--o{ purchase_quotation : "request_id"
    vendor ||--o{ purchase_quotation : "vendor_id"
    purchase_request {
        VARCHAR title
        JSON lines
        BIGINT estimate_minor
        VARCHAR status
        UUID approved_by
        UUID budget_id FK
        BOOLEAN over_budget
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    stock_movement {
        UUID item_id FK
        BIGINT qty
        VARCHAR kind
        VARCHAR ref_type
        UUID ref_id
        VARCHAR reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    inventory_item ||--o{ stock_movement : "item_id"
    student_allergy {
        UUID student_id FK
        VARCHAR allergen
        VARCHAR severity
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student_gate_pass {
        UUID student_id FK
        UUID campus_id FK
        VARCHAR reason
        DATETIME leave_at
        DATETIME return_by
        UUID pickup_id FK
        VARCHAR status
        UUID requested_by FK
        UUID decided_by FK
        DATETIME decided_at
        VARCHAR decision_note
        DATETIME used_at
        UUID used_by_operator FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    supplier_bill {
        UUID po_id FK
        VARCHAR bill_no
        BIGINT amount_minor
        VARCHAR match_status
        VARCHAR status
        UUID approved_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    purchase_order ||--o{ supplier_bill : "po_id"
    team_session {
        UUID club_id FK
        VARCHAR kind
        VARCHAR title
        DATETIME starts_at
        VARCHAR venue
        VARCHAR opponent
        VARCHAR competition
        BOOLEAN away
        VARCHAR status
        VARCHAR result
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    club ||--o{ team_session : "club_id"
    team_session_member {
        UUID session_id FK
        UUID student_id FK
        VARCHAR attendance
        VARCHAR travel_consent
        UUID consent_by
        DATETIME consent_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    team_session ||--o{ team_session_member : "session_id"
    transport_allocation {
        UUID student_id FK
        UUID route_id FK
        UUID stop_id FK
        BOOLEAN active
        DATETIME ended_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    transport_route ||--o{ transport_allocation : "route_id"
    transport_stop ||--o{ transport_allocation : "stop_id"
    transport_route {
        UUID campus_id FK
        VARCHAR code
        VARCHAR name
        UUID vehicle_id FK
        UUID driver_id FK
        VARCHAR attendant_name
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    driver ||--o{ transport_route : "driver_id"
    vehicle ||--o{ transport_route : "vehicle_id"
    transport_stop {
        UUID route_id FK
        VARCHAR name
        BIGINT sequence
        VARCHAR pickup_time
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    transport_route ||--o{ transport_stop : "route_id"
    transport_trip {
        UUID route_id FK
        DATE day
        VARCHAR direction
        UUID vehicle_id FK
        UUID driver_id FK
        VARCHAR status
        TEXT exception_note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    driver ||--o{ transport_trip : "driver_id"
    transport_route ||--o{ transport_trip : "route_id"
    vehicle ||--o{ transport_trip : "vehicle_id"
    vehicle {
        VARCHAR registration_no
        BIGINT capacity
        DATE fitness_valid_until
        DATE insurance_valid_until
        VARCHAR gps_device_ref
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vendor {
        VARCHAR name
        VARCHAR gstin
        VARCHAR bank_account_last4
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    visitor_pass {
        UUID campus_id FK
        VARCHAR visitor_name
        VARCHAR purpose
        VARCHAR host_name
        VARCHAR id_evidence_last4
        VARCHAR token_hash
        DATETIME valid_from
        DATETIME valid_to
        VARCHAR status
        DATETIME checked_in_at
        DATETIME checked_out_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

Cross-domain references: `boarding_event.student_id` → `student`, `canteen_day_close.campus_id` → `campus`, `cctv_camera.campus_id` → `campus`, `cctv_footage_request.decided_by` → `app_user`, `checkup_result.student_id` → `student`, `clinic_visit.student_id` → `student`, `club_member.student_id` → `student`, `counselling_note.student_id` → `student`, `driver.user_id` → `app_user`, `event_registration.student_id` → `student`, `facility_resource.campus_id` → `campus`, `fixed_asset.campus_id` → `campus`, `fixed_asset.disposal_requested_by` → `app_user`, `hostel_allocation.student_id` → `student`, `hostel_leave.student_id` → `student`, `hostel_night_attendance.student_id` → `student`, `lab.campus_id` → `campus`, `lab_booking.section_id` → `section`, `lab_movement.student_id` → `student`, `library_copy.campus_id` → `campus`, `maintenance_plan.campus_id` → `campus`, `maintenance_ticket.campus_id` → `campus`, `meal_plan.campus_id` → `campus`, `meal_subscription.student_id` → `student`, `meal_token.campus_id` → `campus`, `meal_token.student_id` → `student`, `medication_authorization.student_id` → `student`, `mess_subscription.student_id` → `student`, `pos_order.campus_id` → `campus`, `pos_order.student_id` → `student`, `postal_entry.campus_id` → `campus`, `purchase_request.budget_id` → `budget`, `student_allergy.student_id` → `student`, `student_gate_pass.campus_id` → `campus`, `student_gate_pass.decided_by` → `app_user`, `student_gate_pass.pickup_id` → `authorized_pickup`, `student_gate_pass.requested_by` → `app_user`, `student_gate_pass.student_id` → `student`, `student_gate_pass.used_by_operator` → `app_user`, `team_session_member.student_id` → `student`, `transport_allocation.student_id` → `student`, `transport_route.campus_id` → `campus`, `visitor_pass.campus_id` → `campus`

## career

```mermaid
erDiagram
    accreditation_evidence {
        VARCHAR framework
        VARCHAR criterion
        VARCHAR title
        VARCHAR period
        UUID file_id FK
        TEXT source_lineage
        VARCHAR status
        UUID reviewer_user_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    alumni_profile {
        UUID student_id FK
        BOOLEAN opt_in_directory
        BIGINT graduation_year
        VARCHAR headline
        BOOLEAN mentor_available
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    career_profile_consent {
        UUID student_id FK
        DATETIME granted_at
        DATETIME revoked_at
        UUID resume_file_id
        VARCHAR headline
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employer {
        VARCHAR name
        VARCHAR sector
        VARCHAR contact_name
        VARCHAR contact_email
        TEXT notes
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    internship {
        UUID student_id FK
        VARCHAR organisation
        VARCHAR mentor_name
        DATE start_date
        DATE end_date
        VARCHAR status
        TEXT employer_feedback
        JSON log
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    placement_application {
        UUID drive_id FK
        UUID student_id FK
        VARCHAR stage
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    placement_drive ||--o{ placement_application : "drive_id"
    placement_drive {
        UUID employer_id FK
        VARCHAR role_title
        TEXT description
        JSON eligible_program_codes
        BIGINT min_semester
        BIGINT ctc_minor
        DATE drive_date
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employer ||--o{ placement_drive : "employer_id"
    placement_offer {
        UUID application_id FK
        BIGINT ctc_minor
        VARCHAR status
        DATETIME accepted_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    placement_application ||--o{ placement_offer : "application_id"
    research_project {
        VARCHAR title
        UUID pi_user_id FK
        JSON member_user_ids
        VARCHAR funding_agency
        BIGINT grant_minor
        VARCHAR ethics_status
        BOOLEAN restricted
        VARCHAR status
        JSON milestones
        JSON publications
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

Cross-domain references: `accreditation_evidence.file_id` → `stored_file`, `alumni_profile.student_id` → `student`, `career_profile_consent.student_id` → `student`, `internship.student_id` → `student`, `placement_application.student_id` → `student`, `research_project.pi_user_id` → `app_user`

## communications

```mermaid
erDiagram
    bulk_message {
        VARCHAR template_key
        VARCHAR channel
        JSON audience
        JSON preview
        VARCHAR status
        UUID approved_by
        TEXT reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    kb_article {
        VARCHAR title
        TEXT body
        VARCHAR category
        VARCHAR audience
        VARCHAR status
        JSON tags
        BIGINT helpful
        BIGINT not_helpful
        DATETIME updated_at
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    message_delivery {
        VARCHAR event
        VARCHAR recipient_type
        UUID recipient_id
        VARCHAR recipient_masked
        VARCHAR channel
        VARCHAR template_key
        BIGINT template_version
        VARCHAR purpose
        VARCHAR status
        VARCHAR suppressed_reason
        BIGINT attempts
        VARCHAR provider
        VARCHAR provider_message_id
        BOOLEAN sandbox
        TEXT last_error
        TEXT rendered
        VARCHAR dedupe_key
        UUID bulk_id
        DATETIME not_before
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    message_template {
        VARCHAR key
        VARCHAR channel
        VARCHAR language
        BIGINT version_no
        VARCHAR status
        VARCHAR purpose
        VARCHAR subject
        TEXT body
        UUID approved_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    messaging_callback_event {
        VARCHAR provider
        VARCHAR account_ref
        VARCHAR event_id
        JSON payload
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    notice {
        VARCHAR title
        TEXT body
        VARCHAR audience
        UUID campus_id
        DATETIME publish_at
        DATETIME expires_at
        BOOLEAN emergency
        VARCHAR language
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    notification_preference {
        VARCHAR subject_type
        UUID subject_id
        VARCHAR channel
        VARCHAR event
        BOOLEAN enabled
        VARCHAR language
        BIGINT quiet_start_hour
        BIGINT quiet_end_hour
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    poll {
        VARCHAR question
        JSON options
        VARCHAR audience
        DATETIME closes_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    poll_response {
        UUID poll_id
        UUID user_id
        BIGINT option_index
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    ticket {
        VARCHAR category
        VARCHAR subject
        VARCHAR status
        VARCHAR priority
        BOOLEAN sensitive
        UUID assigned_to
        DATETIME sla_due_at
        BOOLEAN escalated
        BIGINT satisfaction
        UUID student_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    ticket_message {
        UUID ticket_id
        UUID author_user_id
        TEXT body
        BOOLEAN internal
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

## core

```mermaid
erDiagram
    audit_event {
        UUID id PK
        UUID tenant_id
        UUID campus_id
        UUID actor_user_id
        VARCHAR actor_label
        VARCHAR action
        VARCHAR target_type
        VARCHAR target_id
        VARCHAR outcome
        TEXT reason
        JSON before
        JSON after
        VARCHAR request_id
        VARCHAR ip
        DATETIME created_at
    }
    idempotency_record {
        UUID actor_user_id
        VARCHAR operation
        VARCHAR key
        VARCHAR fingerprint
        BIGINT status_code
        JSON response
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    job {
        VARCHAR kind
        VARCHAR status
        BIGINT progress
        BIGINT total
        JSON result
        TEXT error_summary
        JSON params
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    numbering_sequence {
        UUID campus_id
        VARCHAR series
        VARCHAR period
        VARCHAR prefix
        BIGINT next_value
        BIGINT padding
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    outbox_event {
        UUID tenant_id
        VARCHAR topic
        VARCHAR dedupe_key
        JSON payload
        VARCHAR status
        BIGINT attempts
        TEXT last_error
        DATETIME available_at
        DATETIME processed_at
        UUID id PK
        DATETIME created_at
        UUID created_by
    }
    stored_file {
        UUID campus_id
        VARCHAR object_key
        VARCHAR display_name
        VARCHAR content_type
        BIGINT size_bytes
        VARCHAR sha256
        VARCHAR scan_status
        VARCHAR purpose
        VARCHAR owner_type
        UUID owner_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

## documents

```mermaid
erDiagram
    bulk_job_item {
        UUID job_id FK
        UUID subject_id
        VARCHAR status
        TEXT error
        UUID issue_id
        BIGINT attempts
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    delivery_attempt {
        VARCHAR target_type
        UUID target_id
        VARCHAR channel
        VARCHAR recipient_masked
        VARCHAR status
        BIGINT attempts
        VARCHAR provider_message_id
        TEXT failure_reason
        BOOLEAN sandbox
        UUID requested_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    document_issue {
        VARCHAR doc_type
        VARCHAR number
        VARCHAR subject_type
        UUID subject_id
        UUID template_version_id
        VARCHAR status
        JSON data
        JSON snapshot
        VARCHAR verification_token
        UUID file_id
        VARCHAR checksum
        VARCHAR render_status
        UUID approved_by
        UUID replaces_id
        TEXT reason
        VARCHAR source_key
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    document_template {
        VARCHAR doc_type
        VARCHAR name
        UUID campus_id
        VARCHAR language
        VARCHAR page_size
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    document_template_version {
        UUID template_id FK
        BIGINT version_no
        VARCHAR status
        JSON schema
        UUID approved_by
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    document_template ||--o{ document_template_version : "template_id"
    document_type {
        VARCHAR code
        VARCHAR name
        VARCHAR numbering_prefix
        BOOLEAN requires_approval
        JSON allowed_fields
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    print_request {
        VARCHAR target_type
        UUID target_id
        VARCHAR copy_kind
        VARCHAR layout
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    receipt {
        VARCHAR number
        UUID campus_id
        UUID payment_id FK
        UUID student_id FK
        BIGINT amount_minor
        VARCHAR currency
        JSON snapshot
        UUID template_version_id FK
        VARCHAR verification_token
        VARCHAR financial_status
        VARCHAR render_status
        BIGINT render_attempts
        UUID file_id
        VARCHAR checksum
        VARCHAR renderer_version
        UUID corrects_receipt_id FK
        TEXT status_reason
        BIGINT print_count
        UUID cancel_requested_by FK
        DATETIME cancel_requested_at
        VARCHAR cancel_request_reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    document_template_version ||--o{ receipt : "template_version_id"
```

Cross-domain references: `bulk_job_item.job_id` → `job`, `receipt.cancel_requested_by` → `app_user`, `receipt.payment_id` → `payment`, `receipt.student_id` → `student`

## entitlements

```mermaid
erDiagram
    campus_feature_policy {
        UUID tenant_id FK
        UUID campus_id
        VARCHAR feature_key FK
        VARCHAR mode
        UUID id PK
        DATETIME created_at
    }
    feature_definition ||--o{ campus_feature_policy : "feature_key"
    entitlement_version {
        UUID tenant_id FK
        BIGINT version_no
        JSON before
        JSON after
        UUID change_request_id
        UUID actor_user_id
        TEXT reason
        UUID id PK
        DATETIME created_at
    }
    feature_change_request {
        UUID tenant_id FK
        JSON changes
        BIGINT expected_version
        JSON impacts
        VARCHAR status
        BOOLEAN sensitive
        TEXT reason
        DATETIME effective_at
        DATETIME expires_at
        UUID requested_by
        UUID approved_by
        BIGINT committed_version
        VARCHAR origin
        UUID id PK
        DATETIME created_at
    }
    feature_definition {
        VARCHAR key PK
        VARCHAR name
        VARCHAR domain
        VARCHAR edition
        BOOLEAN core
        VARCHAR quota_unit
        VARCHAR provider
        BOOLEAN history_protected
        VARCHAR lifecycle
    }
    feature_dependency {
        VARCHAR feature_key PK
        VARCHAR depends_on PK
    }
    feature_definition ||--o{ feature_dependency : "depends_on"
    feature_definition ||--o{ feature_dependency : "feature_key"
    plan {
        VARCHAR code
        VARCHAR name
        VARCHAR edition
        UUID id PK
        DATETIME created_at
    }
    plan_feature {
        UUID plan_version_id PK
        VARCHAR feature_key PK
        BIGINT quota
        BOOLEAN addon
    }
    feature_definition ||--o{ plan_feature : "feature_key"
    plan_version ||--o{ plan_feature : "plan_version_id"
    plan_version {
        UUID plan_id FK
        BIGINT version_no
        VARCHAR status
        VARCHAR currency
        BIGINT price_minor
        VARCHAR billing_unit
        VARCHAR period
        UUID id PK
        DATETIME created_at
    }
    plan ||--o{ plan_version : "plan_id"
    platform_feature_block {
        VARCHAR feature_key FK
        TEXT reason
        BOOLEAN active
        UUID id PK
        DATETIME created_at
    }
    feature_definition ||--o{ platform_feature_block : "feature_key"
    provider_readiness {
        UUID tenant_id FK
        VARCHAR provider
        VARCHAR adapter
        VARCHAR state
        VARCHAR secret_ref
        VARCHAR account_ref
        TEXT notes
        UUID id PK
        DATETIME created_at
    }
    subscription {
        UUID tenant_id FK
        UUID plan_version_id FK
        VARCHAR status
        DATETIME current_period_start
        DATETIME current_period_end
        DATETIME trial_ends_at
        DATETIME grace_ends_at
        UUID scheduled_plan_version_id
        DATETIME scheduled_change_at
        DATETIME cancel_at
        BIGINT quantity
        TEXT notes
        UUID id PK
        DATETIME created_at
    }
    plan_version ||--o{ subscription : "plan_version_id"
    tenant_feature_override {
        UUID tenant_id FK
        VARCHAR feature_key FK
        VARCHAR mode
        BIGINT quota
        DATETIME effective_at
        DATETIME expires_at
        TEXT reason
        UUID actor_user_id
        UUID id PK
        DATETIME created_at
    }
    feature_definition ||--o{ tenant_feature_override : "feature_key"
    usage_counter {
        UUID tenant_id FK
        VARCHAR unit
        VARCHAR period
        BIGINT used
        BIGINT reserved
        UUID id PK
        DATETIME created_at
    }
    usage_event {
        UUID tenant_id FK
        VARCHAR unit
        BIGINT quantity
        VARCHAR dedupe_key
        UUID id PK
        DATETIME created_at
    }
```

## exams

```mermaid
erDiagram
    answer_script {
        UUID batch_id FK
        UUID student_id FK
        VARCHAR code
        UUID file_id FK
        BIGINT pages
        UUID evaluator_id FK
        VARCHAR status
        JSON marks
        BIGINT total
        VARCHAR remarks
        DATETIME evaluated_at
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    evaluation_batch ||--o{ answer_script : "batch_id"
    evaluation_batch {
        UUID session_id FK
        UUID subject_id FK
        VARCHAR component
        JSON questions
        BOOLEAN blind
        VARCHAR status
        UUID released_by FK
        DATETIME released_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ evaluation_batch : "session_id"
    exam_desk_movement {
        UUID paper_id FK
        UUID room_id FK
        VARCHAR item
        VARCHAR action
        BIGINT quantity
        UUID handed_to FK
        VARCHAR serial_from
        VARCHAR serial_to
        VARCHAR note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_paper ||--o{ exam_desk_movement : "paper_id"
    exam_incident {
        UUID paper_id FK
        UUID student_id FK
        VARCHAR kind
        TEXT detail
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_paper ||--o{ exam_incident : "paper_id"
    exam_invigilator {
        UUID paper_id FK
        UUID room_id FK
        UUID user_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_paper ||--o{ exam_invigilator : "paper_id"
    exam_mark_entry {
        UUID session_id FK
        UUID subject_id FK
        UUID student_id FK
        VARCHAR component
        BIGINT marks
        VARCHAR code
        UUID entered_by
        BOOLEAN moderated
        BIGINT moderation_delta
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ exam_mark_entry : "session_id"
    exam_paper {
        UUID session_id FK
        UUID subject_id FK
        DATE on_date
        BIGINT start_period
        BIGINT duration_min
        DATETIME desk_closed_at
        UUID desk_closed_by FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ exam_paper : "session_id"
    exam_registration {
        UUID session_id FK
        UUID student_id FK
        BOOLEAN eligible
        JSON eligibility_snapshot
        TEXT exception_reason
        JSON accommodations
        BOOLEAN hall_ticket_requested
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ exam_registration : "session_id"
    exam_result_version {
        UUID session_id FK
        UUID student_id FK
        BIGINT version_no
        JSON data
        VARCHAR reason
        UUID supersedes
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ exam_result_version : "session_id"
    exam_revaluation {
        UUID session_id FK
        UUID student_id FK
        UUID subject_id FK
        VARCHAR status
        BIGINT fee_minor
        UUID requested_by
        UUID decided_by
        JSON new_marks
        TEXT reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ exam_revaluation : "session_id"
    exam_scheme_version {
        VARCHAR code
        BIGINT version_no
        JSON rules
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_seating {
        UUID paper_id FK
        UUID student_id FK
        UUID room_id FK
        BIGINT seat_no
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_paper ||--o{ exam_seating : "paper_id"
    exam_session {
        UUID academic_year_id FK
        VARCHAR name
        VARCHAR exam_type
        UUID scheme_version_id FK
        JSON section_ids
        VARCHAR status
        DATETIME publish_at
        UUID approved_by
        BIGINT min_attendance_pct
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_scheme_version ||--o{ exam_session : "scheme_version_id"
    obe_attainment_run {
        UUID subject_id FK
        UUID session_id FK
        VARCHAR formula_version
        JSON inputs
        JSON result
        VARCHAR status
        UUID approved_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_session ||--o{ obe_attainment_run : "session_id"
    obe_mapping {
        UUID co_id FK
        VARCHAR component
        UUID po_id FK
        BIGINT weight
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    obe_outcome ||--o{ obe_mapping : "co_id"
    obe_outcome ||--o{ obe_mapping : "po_id"
    obe_outcome {
        VARCHAR kind
        VARCHAR code
        BIGINT version_no
        UUID program_id FK
        UUID subject_id FK
        TEXT statement
        BIGINT target_pct
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    regulatory_export {
        UUID template_id FK
        UUID file_id FK
        BIGINT row_count
        JSON missing
        JSON lineage
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    regulatory_template ||--o{ regulatory_export : "template_id"
    regulatory_template {
        VARCHAR scheme
        BIGINT version_no
        JSON mapping
        BOOLEAN approved_by_institution
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vault_access_log {
        UUID user_id FK
        VARCHAR object_type
        UUID object_id
        VARCHAR action
        VARCHAR outcome
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vault_paper_version {
        UUID paper_id FK
        BIGINT version_no
        JSON question_ids
        JSON blueprint
        UUID author_user_id FK
        UUID reviewer_user_id FK
        VARCHAR status
        DATETIME release_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    exam_paper ||--o{ vault_paper_version : "paper_id"
    vault_question {
        UUID subject_id FK
        VARCHAR topic
        VARCHAR outcome_code
        VARCHAR difficulty
        BIGINT marks
        VARCHAR qtype
        TEXT body_enc
        TEXT answer_key_enc
        UUID author_user_id FK
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

Cross-domain references: `answer_script.evaluator_id` → `app_user`, `answer_script.file_id` → `stored_file`, `answer_script.student_id` → `student`, `evaluation_batch.released_by` → `app_user`, `evaluation_batch.subject_id` → `subject`, `exam_desk_movement.handed_to` → `app_user`, `exam_desk_movement.room_id` → `room`, `exam_incident.student_id` → `student`, `exam_invigilator.room_id` → `room`, `exam_invigilator.user_id` → `app_user`, `exam_mark_entry.student_id` → `student`, `exam_mark_entry.subject_id` → `subject`, `exam_paper.desk_closed_by` → `app_user`, `exam_paper.subject_id` → `subject`, `exam_registration.student_id` → `student`, `exam_result_version.student_id` → `student`, `exam_revaluation.student_id` → `student`, `exam_revaluation.subject_id` → `subject`, `exam_seating.room_id` → `room`, `exam_seating.student_id` → `student`, `exam_session.academic_year_id` → `academic_year`, `obe_attainment_run.subject_id` → `subject`, `obe_outcome.program_id` → `program`, `obe_outcome.subject_id` → `subject`, `regulatory_export.file_id` → `stored_file`, `vault_access_log.user_id` → `app_user`, `vault_paper_version.author_user_id` → `app_user`, `vault_paper_version.reviewer_user_id` → `app_user`, `vault_question.author_user_id` → `app_user`, `vault_question.subject_id` → `subject`

## finance

```mermaid
erDiagram
    bank_statement_line {
        VARCHAR bank_ref
        BIGINT amount_minor
        VARCHAR currency
        DATE value_date
        VARCHAR narration
        VARCHAR status
        UUID matched_payment_id
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    budget {
        VARCHAR fiscal_year
        VARCHAR head
        BIGINT amount_minor
        BIGINT approval_limit_minor
        VARCHAR currency
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    cashier_shift {
        VARCHAR counter
        UUID campus_id
        UUID user_id
        BIGINT opening_float_minor
        BIGINT expected_cash_minor
        BIGINT counted_cash_minor
        BIGINT variance_minor
        VARCHAR status
        DATETIME closed_at
        UUID approved_by
        TEXT note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    chargeback {
        UUID payment_id FK
        BIGINT amount_minor
        VARCHAR status
        VARCHAR provider_ref
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    payment ||--o{ chargeback : "payment_id"
    credit_application {
        UUID student_id FK
        VARCHAR lender
        BIGINT amount_minor
        VARCHAR status
        VARCHAR lender_ref
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    disbursement {
        UUID application_id FK
        BIGINT amount_minor
        VARCHAR reference
        BOOLEAN verified
        UUID payment_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    credit_application ||--o{ disbursement : "application_id"
    fee_concession {
        UUID invoice_line_id FK
        VARCHAR kind
        BIGINT amount_minor
        VARCHAR status
        TEXT reason
        UUID decided_by
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice_line ||--o{ fee_concession : "invoice_line_id"
    fee_head {
        VARCHAR code
        VARCHAR name
        VARCHAR category
        VARCHAR income_account
        BOOLEAN refundable
        BIGINT priority
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_import_batch {
        VARCHAR number
        VARCHAR status
        VARCHAR note
        JSON rows
        BIGINT row_count
        BIGINT student_count
        BIGINT total_minor
        VARCHAR file_sha256
        UUID posted_by
        DATETIME posted_at
        BIGINT invoice_count
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice {
        VARCHAR number
        UUID student_id FK
        VARCHAR applicant_ref
        UUID campus_id FK
        UUID academic_year_id FK
        UUID template_version_id FK
        VARCHAR currency
        VARCHAR status
        VARCHAR source
        JSON provenance
        DATE due_date
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_template_version ||--o{ fee_invoice : "template_version_id"
    fee_invoice_line {
        UUID invoice_id FK
        UUID student_id FK
        VARCHAR fee_head
        VARCHAR description
        BIGINT amount_minor
        BIGINT concession_minor
        BIGINT paid_minor
        BIGINT refunded_minor
        VARCHAR currency
        DATE due_date
        BIGINT priority
        VARCHAR status
        BOOLEAN disputed
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice ||--o{ fee_invoice_line : "invoice_id"
    fee_quotation {
        VARCHAR number
        UUID template_version_id FK
        VARCHAR applicant_ref
        BIGINT total_minor
        VARCHAR currency
        JSON lines
        DATETIME expires_at
        DATETIME accepted_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_template_version ||--o{ fee_quotation : "template_version_id"
    fee_template {
        VARCHAR code
        VARCHAR name
        UUID campus_id FK
        UUID academic_year_id FK
        UUID grade_id FK
        UUID program_id FK
        VARCHAR term
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_template_version {
        UUID template_id FK
        BIGINT version_no
        VARCHAR status
        VARCHAR currency
        JSON lines
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_template ||--o{ fee_template_version : "template_id"
    fee_write_off {
        UUID student_id FK
        UUID invoice_line_id FK
        BIGINT amount_minor
        TEXT reason
        UUID evidence_file_id FK
        VARCHAR status
        UUID decided_by FK
        DATETIME decided_at
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice_line ||--o{ fee_write_off : "invoice_line_id"
    finance_approval_limit {
        VARCHAR action
        VARCHAR role
        BIGINT max_minor
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fiscal_period {
        VARCHAR code
        DATE start_date
        DATE end_date
        VARCHAR status
        DATE reopen_until
        UUID closed_by
        JSON checklist
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    installment {
        UUID plan_id FK
        BIGINT seq
        DATE due_date
        BIGINT amount_minor
        BIGINT paid_minor
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    installment_plan ||--o{ installment : "plan_id"
    installment_plan {
        UUID student_id FK
        UUID invoice_id FK
        BIGINT total_minor
        BIGINT deposit_minor
        VARCHAR currency
        VARCHAR status
        BIGINT version
        JSON terms
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice ||--o{ installment_plan : "invoice_id"
    journal {
        VARCHAR ref
        DATE entry_date
        VARCHAR period
        VARCHAR memo
        VARCHAR source_type
        VARCHAR source_id
        UUID reverses_journal_id FK
        UUID campus_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    journal_line {
        UUID journal_id FK
        VARCHAR account_code
        BIGINT debit_minor
        BIGINT credit_minor
        VARCHAR currency
        UUID student_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    journal ||--o{ journal_line : "journal_id"
    ledger_account {
        VARCHAR code
        VARCHAR name
        VARCHAR kind
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    mandate {
        UUID plan_id FK
        VARCHAR provider
        VARCHAR kind
        BIGINT max_amount_minor
        VARCHAR status
        VARCHAR provider_mandate_id
        UUID consent_ref
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    installment_plan ||--o{ mandate : "plan_id"
    manual_journal_request {
        VARCHAR memo
        JSON lines
        VARCHAR status
        UUID decided_by
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    payment {
        UUID order_id FK
        UUID student_id FK
        UUID campus_id
        VARCHAR mode
        VARCHAR status
        BIGINT amount_minor
        BIGINT unallocated_minor
        BIGINT refunded_minor
        VARCHAR currency
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR provider_payment_id
        VARCHAR reference
        VARCHAR tender_group
        JSON intended_allocations
        UUID cashier_shift_id FK
        UUID journal_id
        DATETIME captured_at
        BOOLEAN settled
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    cashier_shift ||--o{ payment : "cashier_shift_id"
    payment_order ||--o{ payment : "order_id"
    payment_allocation {
        UUID payment_id FK
        UUID invoice_line_id FK
        BIGINT amount_minor
        BOOLEAN reversed
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice_line ||--o{ payment_allocation : "invoice_line_id"
    payment ||--o{ payment_allocation : "payment_id"
    payment_order {
        VARCHAR number
        UUID student_id FK
        UUID created_for_user_id
        BIGINT amount_minor
        VARCHAR currency
        JSON allocations
        VARCHAR status
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR provider_order_id
        VARCHAR checkout_url
        VARCHAR channel
        DATETIME expires_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    payment_provider_account {
        UUID tenant_id FK
        VARCHAR provider
        VARCHAR account_ref
        VARCHAR mode
        VARCHAR secret_ref
        VARCHAR currency
        BOOLEAN active
        UUID id PK
        DATETIME created_at
    }
    petty_cash_entry {
        VARCHAR kind
        BIGINT amount_minor
        VARCHAR description
        UUID evidence_file_id FK
        BIGINT counted_minor
        BIGINT variance_minor
        VARCHAR status
        UUID decided_by FK
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    provider_event {
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR external_event_id
        VARCHAR event_type
        JSON payload
        BOOLEAN signature_verified
        VARCHAR status
        TEXT detail
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    reconciliation_match {
        UUID settlement_id FK
        UUID payment_id FK
        VARCHAR provider_payment_id
        BIGINT amount_minor
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    payment ||--o{ reconciliation_match : "payment_id"
    settlement ||--o{ reconciliation_match : "settlement_id"
    refund {
        UUID payment_id FK
        BIGINT amount_minor
        VARCHAR currency
        VARCHAR source
        UUID invoice_line_id FK
        VARCHAR status
        TEXT reason
        UUID approved_by
        VARCHAR provider_refund_id
        UUID journal_id
        VARCHAR acknowledgement_no
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    fee_invoice_line ||--o{ refund : "invoice_line_id"
    payment ||--o{ refund : "payment_id"
    settlement {
        VARCHAR provider
        VARCHAR provider_account
        VARCHAR settlement_ref
        BIGINT gross_minor
        BIGINT fee_minor
        BIGINT tax_minor
        BIGINT net_minor
        VARCHAR currency
        DATE settled_on
        VARCHAR status
        UUID journal_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

Cross-domain references: `credit_application.student_id` → `student`, `fee_invoice.academic_year_id` → `academic_year`, `fee_invoice.campus_id` → `campus`, `fee_invoice.student_id` → `student`, `fee_invoice_line.student_id` → `student`, `fee_template.academic_year_id` → `academic_year`, `fee_template.campus_id` → `campus`, `fee_template.grade_id` → `grade`, `fee_template.program_id` → `program`, `fee_write_off.decided_by` → `app_user`, `fee_write_off.evidence_file_id` → `stored_file`, `fee_write_off.student_id` → `student`, `installment_plan.student_id` → `student`, `payment.student_id` → `student`, `payment_order.student_id` → `student`, `petty_cash_entry.decided_by` → `app_user`, `petty_cash_entry.evidence_file_id` → `stored_file`

## identity

```mermaid
erDiagram
    app_user {
        VARCHAR email
        VARCHAR full_name
        VARCHAR phone
        VARCHAR password_hash
        VARCHAR status
        JSON platform_roles
        VARCHAR mfa_secret
        BOOLEAN mfa_enabled
        BIGINT failed_logins
        DATETIME locked_until
        UUID reseller_id
        VARCHAR preferred_language
        UUID id PK
        DATETIME created_at
    }
    auth_session {
        UUID user_id FK
        VARCHAR token_hash
        UUID membership_id
        BOOLEAN is_platform
        BOOLEAN mfa_verified
        DATETIME expires_at
        DATETIME revoked_at
        VARCHAR user_agent
        VARCHAR ip
        VARCHAR csrf_token
        UUID id PK
        DATETIME created_at
    }
    app_user ||--o{ auth_session : "user_id"
    password_reset_token {
        UUID user_id FK
        VARCHAR token_hash
        DATETIME expires_at
        DATETIME used_at
        UUID id PK
        DATETIME created_at
    }
    app_user ||--o{ password_reset_token : "user_id"
```

## inbox

```mermaid
erDiagram
    work_item {
        VARCHAR kind
        VARCHAR title
        TEXT detail
        VARCHAR assignee_role
        UUID assignee_user_id
        VARCHAR source_topic
        VARCHAR source_key
        JSON payload
        BIGINT amount_minor
        VARCHAR currency
        VARCHAR status
        UUID closed_by
        DATETIME closed_at
        TEXT resolution
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

## lms

```mermaid
erDiagram
    lms_accommodation {
        UUID student_id FK
        BIGINT extra_time_pct
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_assignment {
        UUID course_id FK
        VARCHAR title
        TEXT instructions
        BIGINT max_marks
        DATETIME due_at
        VARCHAR late_policy
        BIGINT late_penalty_pct
        BOOLEAN allow_resubmit
        JSON rubric
        VARCHAR status
        BOOLEAN group_work
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_assignment : "course_id"
    lms_attempt {
        UUID quiz_id FK
        UUID student_id FK
        BIGINT attempt_no
        DATETIME started_at
        DATETIME deadline_at
        JSON question_order
        JSON draft_answers
        VARCHAR status
        DATETIME submitted_at
        BIGINT auto_score
        BIGINT manual_score
        BIGINT max_score
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_quiz ||--o{ lms_attempt : "quiz_id"
    lms_attempt_answer {
        UUID attempt_id FK
        JSON answers
        DATETIME submitted_at
        BIGINT late_by_s
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_attempt ||--o{ lms_attempt_answer : "attempt_id"
    lms_bookmark {
        UUID course_id FK
        UUID student_id FK
        VARCHAR lesson_key
        BIGINT position_s
        VARCHAR note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_bookmark : "course_id"
    lms_certificate {
        UUID course_id FK
        UUID student_id FK
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_certificate : "course_id"
    lms_course {
        VARCHAR code
        VARCHAR title
        TEXT description
        UUID academic_year_id FK
        UUID section_id FK
        UUID subject_id FK
        UUID owner_user_id FK
        VARCHAR status
        UUID published_version_id
        JSON completion_rule
        JSON category_weights
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course_version {
        UUID course_id FK
        BIGINT version_no
        VARCHAR status
        UUID reviewed_by
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_course_version : "course_id"
    lms_discussion {
        UUID course_id FK
        UUID parent_id
        UUID author_user_id
        TEXT body
        VARCHAR status
        UUID moderated_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_discussion : "course_id"
    lms_enrollment {
        UUID course_id FK
        UUID student_id FK
        UUID enrollment_id FK
        VARCHAR status
        DATETIME completed_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_enrollment : "course_id"
    lms_extension {
        UUID assignment_id FK
        UUID student_id FK
        DATETIME due_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_assignment ||--o{ lms_extension : "assignment_id"
    lms_grade {
        UUID course_id FK
        UUID student_id FK
        VARCHAR item_type
        UUID item_id
        BIGINT score
        BIGINT max_score
        BOOLEAN published
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_grade : "course_id"
    lms_grade_sync {
        UUID course_id FK
        UUID student_id FK
        VARCHAR sync_key
        BIGINT percentage_x100
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_grade_sync : "course_id"
    lms_lesson {
        UUID version_id FK
        UUID unit_id FK
        VARCHAR lesson_key
        VARCHAR title
        VARCHAR kind
        TEXT body
        UUID resource_file_id FK
        VARCHAR external_url
        TEXT captions
        BIGINT duration_s
        VARCHAR prerequisite_key
        BIGINT ordinal
        BOOLEAN offline_allowed
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_unit ||--o{ lms_lesson : "unit_id"
    lms_course_version ||--o{ lms_lesson : "version_id"
    lms_live_session {
        UUID course_id FK
        VARCHAR title
        DATETIME starts_at
        VARCHAR provider_ref
        BOOLEAN recording_consent
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_live_session : "course_id"
    lms_offline_grant {
        UUID course_id FK
        UUID student_id FK
        VARCHAR device_id
        JSON lesson_keys
        DATETIME expires_at
        DATETIME revoked_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_offline_grant : "course_id"
    lms_progress {
        UUID course_id FK
        UUID student_id FK
        VARCHAR lesson_key
        BIGINT position_s
        BOOLEAN completed
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_progress : "course_id"
    lms_progress_event {
        UUID course_id
        UUID student_id
        VARCHAR lesson_key
        VARCHAR kind
        BIGINT position_s
        VARCHAR op_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_question {
        UUID course_id FK
        VARCHAR question_key
        BIGINT version_no
        VARCHAR kind
        TEXT prompt
        JSON options
        JSON answer
        BIGINT marks
        JSON tags
        VARCHAR difficulty
        VARCHAR outcome
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_question : "course_id"
    lms_quiz {
        UUID course_id FK
        VARCHAR title
        JSON question_ids
        BIGINT time_limit_s
        BIGINT attempts_allowed
        BOOLEAN randomize
        DATETIME opens_at
        DATETIME closes_at
        DATETIME answers_release_at
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course ||--o{ lms_quiz : "course_id"
    lms_submission {
        UUID assignment_id FK
        UUID student_id FK
        BIGINT attempt_no
        VARCHAR status
        TEXT text
        UUID file_id FK
        DATETIME submitted_at
        BOOLEAN is_late
        BIGINT marks
        JSON rubric_scores
        TEXT feedback
        UUID graded_by
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_assignment ||--o{ lms_submission : "assignment_id"
    lms_submission_snapshot {
        UUID submission_id FK
        TEXT text
        UUID file_id
        DATETIME submitted_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_submission ||--o{ lms_submission_snapshot : "submission_id"
    lms_unit {
        UUID version_id FK
        VARCHAR title
        BIGINT ordinal
        JSON outcomes
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    lms_course_version ||--o{ lms_unit : "version_id"
```

Cross-domain references: `lms_accommodation.student_id` → `student`, `lms_attempt.student_id` → `student`, `lms_bookmark.student_id` → `student`, `lms_certificate.student_id` → `student`, `lms_course.academic_year_id` → `academic_year`, `lms_course.owner_user_id` → `app_user`, `lms_course.section_id` → `section`, `lms_course.subject_id` → `subject`, `lms_enrollment.enrollment_id` → `enrollment`, `lms_enrollment.student_id` → `student`, `lms_extension.student_id` → `student`, `lms_grade.student_id` → `student`, `lms_grade_sync.student_id` → `student`, `lms_lesson.resource_file_id` → `stored_file`, `lms_offline_grant.student_id` → `student`, `lms_progress.student_id` → `student`, `lms_submission.file_id` → `stored_file`, `lms_submission.student_id` → `student`

## migration

```mermaid
erDiagram
    import_batch {
        UUID project_id FK
        BIGINT batch_no
        VARCHAR run_label
        VARCHAR status
        BIGINT rows
        BIGINT first_row_no
        BIGINT last_row_no
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ import_batch : "project_id"
    import_lineage {
        UUID project_id FK
        VARCHAR entity
        UUID target_id
        VARCHAR source_system
        VARCHAR source_id
        VARCHAR action
        BIGINT batch_no
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ import_lineage : "project_id"
    mapping_version {
        UUID project_id FK
        BIGINT version_no
        JSON rules
        JSON lookups
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ mapping_version : "project_id"
    migration_fee_history {
        UUID project_id FK
        UUID student_id FK
        VARCHAR source_system
        VARCHAR legacy_receipt_no
        DATE paid_on
        VARCHAR kind
        BIGINT amount_minor
        VARCHAR mode
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ migration_fee_history : "project_id"
    migration_file {
        UUID project_id FK
        UUID file_id FK
        VARCHAR display_name
        BIGINT rows
        VARCHAR fingerprint
        VARCHAR batch_label
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ migration_file : "project_id"
    migration_opening_balance {
        UUID project_id FK
        UUID student_id
        VARCHAR fee_head_code
        BIGINT amount_minor
        VARCHAR currency
        VARCHAR source_ref
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ migration_opening_balance : "project_id"
    migration_project {
        VARCHAR name
        VARCHAR source_system
        VARCHAR status
        UUID requested_by
        UUID approved_by
        BIGINT approved_mapping_version
        JSON checkpoint
        JSON inventory
        BIGINT quality_score
        DATETIME delta_watermark
        DATETIME cutover_at
        UUID signed_off_by
        BOOLEAN cancel_requested
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    reconciliation_report {
        UUID project_id FK
        VARCHAR status
        JSON data
        UUID finance_signed_off_by
        TEXT note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ reconciliation_report : "project_id"
    source_id_map {
        VARCHAR source_system
        VARCHAR entity
        VARCHAR source_id
        UUID target_id
        VARCHAR fingerprint
        BIGINT target_version
        UUID project_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    staging_row {
        UUID project_id FK
        UUID migration_file_id FK
        BIGINT row_no
        BIGINT file_line
        VARCHAR entity
        VARCHAR source_id
        JSON raw
        JSON normalized
        VARCHAR status
        VARCHAR planned_action
        VARCHAR fingerprint
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_file ||--o{ staging_row : "migration_file_id"
    migration_project ||--o{ staging_row : "project_id"
    validation_issue {
        UUID project_id FK
        UUID staging_row_id FK
        BIGINT row_no
        VARCHAR field
        VARCHAR severity
        TEXT message
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    migration_project ||--o{ validation_issue : "project_id"
    staging_row ||--o{ validation_issue : "staging_row_id"
```

Cross-domain references: `migration_fee_history.student_id` → `student`, `migration_file.file_id` → `stored_file`

## people

```mermaid
erDiagram
    appraisal {
        UUID employee_id FK
        VARCHAR cycle
        JSON goals
        TEXT self_review
        TEXT manager_review
        BIGINT rating
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ appraisal : "employee_id"
    bank_change_request {
        UUID employee_id FK
        VARCHAR old_last4
        VARCHAR new_last4
        VARCHAR bank_name
        VARCHAR reason
        VARCHAR status
        UUID decided_by FK
        DATETIME decided_at
        VARCHAR decision_note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ bank_change_request : "employee_id"
    designation {
        VARCHAR code
        VARCHAR name
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee {
        VARCHAR employee_no
        UUID user_id FK
        VARCHAR full_name
        UUID campus_id FK
        UUID department_id FK
        UUID designation_id FK
        VARCHAR status
        DATE join_date
        DATE date_of_birth
        DATE exit_date
        VARCHAR bank_account_last4
        JSON qualifications
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    designation ||--o{ employee : "designation_id"
    employee_contract_version {
        UUID employee_id FK
        BIGINT version_no
        DATE start_date
        DATE end_date
        JSON terms
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ employee_contract_version : "employee_id"
    expense_claim {
        UUID employee_id FK
        VARCHAR category
        BIGINT amount_minor
        VARCHAR currency
        TEXT description
        UUID evidence_file_id
        VARCHAR status
        UUID decided_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ expense_claim : "employee_id"
    job_applicant {
        UUID vacancy_id FK
        VARCHAR full_name
        VARCHAR email
        VARCHAR phone
        UUID resume_file_id FK
        VARCHAR stage
        BIGINT offer_ctc_minor
        UUID employee_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vacancy ||--o{ job_applicant : "vacancy_id"
    job_interview {
        UUID applicant_id FK
        DATETIME scheduled_at
        JSON panel_user_ids
        TEXT feedback
        BIGINT score
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    job_applicant ||--o{ job_interview : "applicant_id"
    onboarding_task {
        UUID employee_id FK
        VARCHAR title
        VARCHAR kind
        BOOLEAN done
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ onboarding_task : "employee_id"
    payroll_access_log {
        UUID actor_user_id
        VARCHAR resource
        VARCHAR resource_id
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    payroll_line {
        UUID run_id FK
        UUID employee_id FK
        UUID structure_version_id
        BIGINT paid_days
        BIGINT period_days
        BIGINT gross_minor
        BIGINT deductions_minor
        BIGINT net_minor
        JSON detail
        VARCHAR exception
        BOOLEAN held
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ payroll_line : "employee_id"
    payroll_run ||--o{ payroll_line : "run_id"
    payroll_run {
        VARCHAR period
        VARCHAR status
        VARCHAR currency
        BIGINT gross_minor
        BIGINT deductions_minor
        BIGINT net_minor
        JSON warnings
        UUID approved_by
        DATETIME locked_at
        BOOLEAN bank_export_generated
        BOOLEAN payment_confirmed
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    salary_structure_version {
        UUID employee_id FK
        BIGINT version_no
        DATE effective_from
        VARCHAR currency
        JSON components
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ salary_structure_version : "employee_id"
    staff_attendance {
        UUID employee_id FK
        DATE day
        VARCHAR status
        VARCHAR source
        BIGINT overtime_minutes
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ staff_attendance : "employee_id"
    staff_leave_balance {
        UUID employee_id FK
        VARCHAR leave_type
        BIGINT year
        BIGINT balance_half_days
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ staff_leave_balance : "employee_id"
    staff_leave_request {
        UUID employee_id FK
        VARCHAR leave_type
        DATE start_date
        DATE end_date
        BIGINT half_days
        TEXT reason
        VARCHAR status
        UUID decided_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    employee ||--o{ staff_leave_request : "employee_id"
    staff_shift {
        VARCHAR name
        VARCHAR start_time
        VARCHAR end_time
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    statutory_rule {
        VARCHAR code
        BIGINT version_no
        VARCHAR basis
        BIGINT rate_bps
        BIGINT flat_minor
        BIGINT cap_minor
        BIGINT applies_below_gross_minor
        DATE effective_from
        BOOLEAN verified
        VARCHAR verified_by
        TEXT notes
        BOOLEAN active
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    vacancy {
        VARCHAR title
        UUID department_id FK
        UUID campus_id FK
        TEXT description
        BIGINT openings
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
```

Cross-domain references: `bank_change_request.decided_by` → `app_user`, `employee.campus_id` → `campus`, `employee.department_id` → `department`, `employee.user_id` → `app_user`, `job_applicant.resume_file_id` → `stored_file`, `vacancy.campus_id` → `campus`, `vacancy.department_id` → `department`

## students

```mermaid
erDiagram
    authorized_pickup {
        UUID student_id FK
        VARCHAR full_name
        VARCHAR relation
        VARCHAR phone_last4
        DATE valid_to
        DATETIME revoked_at
        TEXT revoked_reason
        VARCHAR pass_code_hash
        UUID guardian_id FK
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    guardian ||--o{ authorized_pickup : "guardian_id"
    student ||--o{ authorized_pickup : "student_id"
    campus_transfer_request {
        UUID student_id FK
        UUID from_campus_id FK
        UUID to_campus_id FK
        UUID to_section_id FK
        TEXT reason
        VARCHAR status
        UUID decided_by FK
        DATETIME decided_at
        VARCHAR decision_note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ campus_transfer_request : "student_id"
    consent {
        VARCHAR subject_type
        UUID subject_id
        VARCHAR purpose
        VARCHAR channel
        BOOLEAN granted
        TEXT evidence
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    discipline_incident {
        UUID student_id FK
        DATE occurred_on
        VARCHAR category
        TEXT description
        VARCHAR status
        TEXT action_taken
        BOOLEAN family_informed
        UUID closed_by FK
        DATETIME closed_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ discipline_incident : "student_id"
    guardian {
        UUID user_id FK
        VARCHAR full_name
        VARCHAR phone
        VARCHAR email
        BOOLEAN phone_verified
        VARCHAR preferred_language
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    guardian_student {
        UUID guardian_id FK
        UUID student_id FK
        VARCHAR relationship
        BOOLEAN can_view
        BOOLEAN can_pay
        BOOLEAN is_primary
        BOOLEAN verified
        DATE valid_from
        DATE valid_to
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    guardian ||--o{ guardian_student : "guardian_id"
    student ||--o{ guardian_student : "student_id"
    student {
        UUID campus_id FK
        VARCHAR admission_no
        VARCHAR first_name
        VARCHAR last_name
        DATE date_of_birth
        VARCHAR gender
        VARCHAR status
        BOOLEAN is_adult
        VARCHAR guardian_visibility
        UUID user_id FK
        VARCHAR house
        VARCHAR blood_group
        TEXT address
        JSON custom
        UUID source_application_id
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student_achievement {
        UUID student_id FK
        VARCHAR title
        VARCHAR category
        VARCHAR level
        DATE awarded_on
        TEXT description
        UUID evidence_file_id FK
        BIGINT house_points
        VARCHAR status
        UUID verified_by FK
        DATETIME verified_at
        VARCHAR decision_note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ student_achievement : "student_id"
    student_document {
        UUID student_id FK
        VARCHAR doc_type
        UUID file_id FK
        UUID verified_by
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ student_document : "student_id"
    student_event {
        UUID student_id FK
        VARCHAR kind
        JSON detail
        TEXT reason
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ student_event : "student_id"
    student_external_id {
        UUID student_id FK
        VARCHAR scheme
        VARCHAR value
        UUID consent_ref
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    student ||--o{ student_external_id : "student_id"
```

Cross-domain references: `campus_transfer_request.decided_by` → `app_user`, `campus_transfer_request.from_campus_id` → `campus`, `campus_transfer_request.to_campus_id` → `campus`, `campus_transfer_request.to_section_id` → `section`, `discipline_incident.closed_by` → `app_user`, `guardian.user_id` → `app_user`, `student.campus_id` → `campus`, `student.user_id` → `app_user`, `student_achievement.evidence_file_id` → `stored_file`, `student_achievement.verified_by` → `app_user`, `student_document.file_id` → `stored_file`

## studios

```mermaid
erDiagram
    automation_rule {
        VARCHAR key
        VARCHAR name
        VARCHAR trigger_topic
        VARCHAR condition
        JSON actions
        VARCHAR status
        BOOLEAN emergency_stopped
        BOOLEAN bulk
        UUID approved_by
        BIGINT max_runs_per_hour
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    automation_run {
        UUID rule_id FK
        VARCHAR dedupe_key
        VARCHAR status
        BIGINT depth
        JSON detail
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    automation_rule ||--o{ automation_run : "rule_id"
    custom_field_definition {
        VARCHAR entity
        VARCHAR key
        JSON label
        VARCHAR field_type
        JSON options
        BOOLEAN required
        JSON validation
        VARCHAR sensitivity
        BOOLEAN searchable
        VARCHAR status
        BIGINT version
        JSON pending_change
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    dashboard_layout {
        VARCHAR role
        BIGINT version_no
        JSON widgets
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    form_definition {
        VARCHAR key
        VARCHAR name
        VARCHAR purpose
        BOOLEAN is_public
        JSON action
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    form_submission {
        UUID form_id FK
        UUID form_version_id FK
        VARCHAR idempotency_key
        JSON data
        VARCHAR status
        UUID submitted_by
        BOOLEAN is_public
        VARCHAR domain_record_type
        UUID domain_record_id
        VARCHAR language
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    form_definition ||--o{ form_submission : "form_id"
    form_version ||--o{ form_submission : "form_version_id"
    form_version {
        UUID form_id FK
        BIGINT version_no
        JSON schema
        VARCHAR status
        UUID published_by
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    form_definition ||--o{ form_version : "form_id"
    report_definition {
        VARCHAR key
        VARCHAR name
        VARCHAR dataset
        BIGINT current_version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    report_export {
        UUID report_id FK
        UUID schedule_id
        UUID recipient_user_id
        UUID file_id FK
        VARCHAR status
        BIGINT row_count
        DATETIME expires_at
        DATETIME revoked_at
        JSON filter_snapshot
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    report_definition ||--o{ report_export : "report_id"
    report_schedule {
        UUID report_id FK
        VARCHAR frequency
        JSON recipient_user_ids
        BOOLEAN active
        DATETIME last_run_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    report_definition ||--o{ report_schedule : "report_id"
    report_version {
        UUID report_id FK
        BIGINT version_no
        JSON spec
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    report_definition ||--o{ report_version : "report_id"
    site_page {
        VARCHAR path
        VARCHAR title
        VARCHAR seo_description
        JSON blocks
        BIGINT nav_order
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    site_version {
        BIGINT version_no
        JSON snapshot
        BOOLEAN is_live
        UUID published_by
        TEXT note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_definition {
        VARCHAR key
        VARCHAR name
        VARCHAR domain
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_delegation {
        UUID from_user_id
        UUID to_user_id
        DATETIME valid_until
        TEXT reason
        BOOLEAN revoked
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_instance {
        UUID definition_id FK
        UUID version_id FK
        VARCHAR status
        JSON current_nodes
        JSON data
        VARCHAR subject_type
        UUID subject_id
        UUID started_by
        JSON outcome
        BIGINT version
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_definition ||--o{ workflow_instance : "definition_id"
    workflow_version ||--o{ workflow_instance : "version_id"
    workflow_task {
        UUID instance_id FK
        VARCHAR node_id
        VARCHAR assignee_role
        UUID assignee_user_id
        VARCHAR status
        DATETIME due_at
        BOOLEAN escalated
        UUID decided_by
        DATETIME decided_at
        TEXT comment
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_instance ||--o{ workflow_task : "instance_id"
    workflow_transition_event {
        UUID instance_id FK
        VARCHAR kind
        VARCHAR node_id
        UUID actor_user_id
        JSON detail
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_instance ||--o{ workflow_transition_event : "instance_id"
    workflow_version {
        UUID definition_id FK
        BIGINT version_no
        JSON graph
        VARCHAR status
        UUID reviewed_by
        UUID published_by
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    workflow_definition ||--o{ workflow_version : "definition_id"
```

Cross-domain references: `report_export.file_id` → `stored_file`

## tenancy

```mermaid
erDiagram
    branding_version {
        BIGINT version_no
        VARCHAR status
        JSON theme
        DATETIME published_at
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    campus {
        VARCHAR code
        VARCHAR name
        TEXT address
        VARCHAR phone
        VARCHAR status
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    membership {
        UUID user_id FK
        JSON roles
        JSON campus_ids
        VARCHAR status
        JSON department_ids
        DATETIME valid_until
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    reseller {
        VARCHAR name
        BIGINT commission_bps
        VARCHAR status
        UUID id PK
        DATETIME created_at
    }
    retention_rule {
        VARCHAR domain
        BIGINT keep_months
        VARCHAR basis
        VARCHAR status
        UUID approved_by FK
        DATETIME decided_at
        VARCHAR decision_note
        UUID id PK
        UUID tenant_id
        DATETIME created_at
        UUID created_by
    }
    support_access_grant {
        UUID id PK
        UUID tenant_id FK
        UUID support_user_id FK
        TEXT reason
        UUID approved_by
        DATETIME expires_at
        DATETIME created_at
    }
    tenant ||--o{ support_access_grant : "tenant_id"
    tenant {
        VARCHAR slug
        VARCHAR name
        VARCHAR edition
        VARCHAR lifecycle
        BOOLEAN is_demo
        DATETIME demo_expires_at
        VARCHAR timezone
        VARCHAR currency
        BIGINT config_version
        VARCHAR group_name
        UUID reseller_id
        UUID customer_success_owner
        JSON branding
        JSON settings
        BOOLEAN migration_mode
        UUID id PK
        DATETIME created_at
    }
```

Cross-domain references: `membership.user_id` → `app_user`, `retention_rule.approved_by` → `app_user`, `support_access_grant.support_user_id` → `app_user`

