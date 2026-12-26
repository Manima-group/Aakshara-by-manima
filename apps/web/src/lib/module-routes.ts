/**
 * Navigation + expected API endpoints per module (V4-33 route groups).
 * Entries marked `workspace` render the generic ModuleWorkspace against `endpoint`; the integration lead
 * aligns these paths with the merged API. A 404 shows "Not available in this build" — never mock data.
 */
export type Column = { key: string; label: string; kind?: "money" | "date" | "status" | "text" };

export type ModuleRoute = {
  slug: string; // /app/<slug>
  label: string;
  group: string;
  features: string[]; // any of these enabled
  permissions: string[]; // any of these held
  endpoint?: string; // expected list endpoint under /api/v1
  columns?: Column[];
  description?: string;
  workspace?: boolean;
  edition?: "school" | "college";
  /** A required filter chosen from another list before the endpoint is called (e.g. attendance per section). */
  picker?: { param: string; label: string; source: string; optionLabel: string };
};

const c = (key: string, label: string, kind?: Column["kind"]): Column => ({ key, label, kind });

export const MODULE_ROUTES: ModuleRoute[] = [
  // Core (wired screens)
  { slug: "inbox", label: "Inbox", group: "Overview", features: ["core.tenancy"], permissions: [] },
  { slug: "students", label: "Students", group: "Students", features: ["student.master"], permissions: ["students.student.read"] },
  { slug: "discipline", label: "Discipline", group: "Students", features: ["student.discipline"], permissions: ["students.discipline.create"] },
  { slug: "academics", label: "Academic structure", group: "Academics", features: ["academics.structure"], permissions: ["academics.structure.read"] },
  { slug: "setup", label: "Setup guide", group: "Settings", features: ["core.tenancy"],
    permissions: ["academics.structure.administer", "finance.fee.administer", "people.employee.create", "campus.transport.administer", "campus.hostel.administer"] },
  { slug: "regulatory", label: "Government returns", group: "Settings", features: ["integration.gov"], permissions: ["regulatory.template.read", "regulatory.export.read"] },
  { slug: "members", label: "Staff & roles", group: "Settings", features: ["core.rbac"], permissions: ["tenancy.member.read"] },
  { slug: "audit", label: "Audit history", group: "Settings", features: ["core.audit"], permissions: ["audit.event.read"] },
  { slug: "retention", label: "Data retention", group: "Settings", features: ["core.tenancy"], permissions: ["tenancy.retention.read"] },
  { slug: "entitlements", label: "Modules & features", group: "Settings", features: ["core.tenancy"], permissions: ["tenancy.entitlement.request"] },
  { slug: "branding", label: "Branding", group: "Settings", features: ["documents.whitelabel"], permissions: ["tenancy.branding.update"] },

  // Parallel workstreams (generic workspace until dedicated screens land)
  { slug: "admissions", label: "Admissions pipeline", group: "Admissions", features: ["admissions.crm"], permissions: ["admissions.lead.read", "admissions.application.read"], workspace: true,
    endpoint: "/admissions/applications", columns: [c("application_no", "Application"), c("student_name", "Applicant"), c("guardian_name", "Guardian"), c("status", "Status", "status"), c("submitted_at", "Submitted", "date")] },
  { slug: "attendance", label: "Attendance", group: "Academics", features: ["academics.attendance"], permissions: ["academics.attendance.read"], workspace: true,
    endpoint: "/academics/attendance/sessions", picker: { param: "section_id", label: "Section", source: "/academics/sections", optionLabel: "name" }, columns: [c("on_date", "Date", "date"), c("kind", "Type"), c("period", "Period"), c("status", "Status", "status")] },
  { slug: "class-check-in", label: "Class check-in (QR)", group: "Academics", features: ["academics.attendance"], permissions: ["academics.attendance.create"] },
  { slug: "timetable", label: "Timetable", group: "Academics", features: ["academics.timetable"], permissions: ["academics.timetable.read"], workspace: true,
    endpoint: "/academics/timetable/mine", columns: [c("day", "Day"), c("period", "Period"), c("subject", "Subject"), c("room", "Room")] },
  { slug: "lesson-plans", label: "Lesson plans", group: "Academics", features: ["academics.lesson_plan"], permissions: ["academics.lesson_plan.read"] },
  { slug: "rollover", label: "Year rollover", group: "Academics", features: ["academics.rollover"], permissions: ["academics.rollover.read"], workspace: true,
    description: "Rollover runs are previewed and committed per academic year; open a run from Academic structure." },
  { slug: "exams", label: "Examinations", group: "Exams", features: ["academics.exams"], permissions: ["exams.exam.read", "exams.marks.read", "exams.result.read"], workspace: true,
    endpoint: "/exams/sessions", columns: [c("name", "Exam"), c("exam_type", "Type"), c("status", "Status", "status"), c("publish_at", "Results publish", "date")] },
  { slug: "evaluation", label: "On-screen evaluation", group: "Exams", features: ["exams.digital_evaluation"], permissions: ["exams.evaluation.evaluate", "exams.evaluation.administer"] },
  { slug: "homework", label: "Homework & diary", group: "Academics", features: ["academics.diary"], permissions: ["academics.diary.create"] },
  { slug: "ptm", label: "Parent-teacher meetings", group: "Academics", features: ["academics.ptm"], permissions: ["academics.ptm.create"] },
  { slug: "credits", label: "Credits & records", group: "Academics", features: ["academics.credits"], permissions: ["academics.credits.read"], edition: "college" },
  { slug: "affiliation", label: "University affiliation", group: "Academics", features: ["academics.affiliation"], permissions: ["academics.affiliation.read"], edition: "college" },
  { slug: "lms", label: "Aakshara Learn", group: "Learning", features: ["lms.core"], permissions: ["lms.course.read"], workspace: true,
    endpoint: "/lms/courses", columns: [c("title", "Course"), c("code", "Code"), c("status", "Status", "status")] },
  { slug: "fees", label: "Fees & invoices", group: "Finance", features: ["finance.fees"], permissions: ["finance.invoice.read"], workspace: true,
    endpoint: "/finance/invoices", columns: [c("number", "Invoice"), c("student_name", "Student"), c("admission_no", "Admission no."), c("total_minor", "Total", "money"), c("paid_minor", "Paid", "money"), c("due_minor", "Due", "money"), c("due_date", "Due date", "date"), c("status", "Status", "status")] },
  { slug: "cashier", label: "Cashier counter", group: "Finance", features: ["finance.offline"], permissions: ["finance.cashier.operate"], workspace: true,
    endpoint: "/finance/shifts", columns: [c("created_at", "Opened", "date"), c("status", "Status", "status"), c("expected_cash_minor", "Expected", "money")] },
  { slug: "payments", label: "Payments", group: "Finance", features: ["finance.fees"], permissions: ["finance.payment.read"], workspace: true,
    endpoint: "/finance/payments", columns: [c("reference", "Reference"), c("amount_minor", "Amount", "money"), c("mode", "Mode"), c("status", "Status", "status"), c("captured_at", "Date", "date")] },
  { slug: "refunds", label: "Refunds", group: "Finance", features: ["finance.refund"], permissions: ["finance.refund.read"], workspace: true,
    endpoint: "/finance/refunds", columns: [c("amount_minor", "Amount", "money"), c("status", "Status", "status"), c("created_at", "Requested", "date")] },
  { slug: "ledger", label: "Ledger & close", group: "Finance", features: ["finance.accounts", "finance.ledger"], permissions: ["finance.ledger.read"], workspace: true,
    endpoint: "/finance/periods", columns: [c("code", "Period"), c("start_date", "Starts", "date"), c("end_date", "Ends", "date"), c("status", "Status", "status")] },
  { slug: "reconciliation", label: "Reconciliation", group: "Finance", features: ["finance.reconcile"], permissions: ["finance.reconcile.read"], workspace: true,
    endpoint: "/finance/reconciliation/variance", columns: [c("reference", "Reference"), c("variance_minor", "Variance", "money"), c("status", "Status", "status")] },
  { slug: "budgets", label: "Budgets", group: "Finance", features: ["finance.budget"], permissions: ["finance.budget.read"] },
  { slug: "finance-exceptions", label: "Write-offs & petty cash", group: "Finance", features: ["finance.ledger"], permissions: ["finance.writeoff.read", "finance.pettycash.read"] },
  { slug: "receipts", label: "Receipts", group: "Finance", features: ["documents.receipts"], permissions: ["documents.receipt.read"], workspace: true,
    endpoint: "/receipts", columns: [c("number", "Receipt"), c("student_name", "Student"), c("admission_no", "Admission no."), c("amount_minor", "Amount", "money"), c("financial_status", "Status", "status"), c("issued_at", "Issued", "date")] },
  { slug: "certificates", label: "Certificates", group: "Documents", features: ["documents.receipts"], permissions: ["documents.issue.read"] },
  { slug: "documents", label: "Document Studio", group: "Documents", features: ["documents.studio"], permissions: ["documents.template.read"], workspace: true,
    endpoint: "/documents/templates", columns: [c("name", "Template"), c("doc_type", "Type"), c("page_size", "Page size")] },
  { slug: "hr", label: "People & HR", group: "People", features: ["people.hr"], permissions: ["people.employee.read"], workspace: true,
    endpoint: "/people/employees", columns: [c("employee_no", "Employee"), c("full_name", "Name"), c("join_date", "Joined", "date"), c("status", "Status", "status")] },
  { slug: "bank-changes", label: "Salary bank changes", group: "People", features: ["people.hr"], permissions: ["people.employee.update", "people.salary.administer"] },
  { slug: "my-hr", label: "My leave & payslips", group: "People", features: ["people.hr"], permissions: ["people.self.read"] },
  { slug: "payroll", label: "Payroll", group: "People", features: ["people.payroll"], permissions: ["people.payroll.read"], workspace: true,
    endpoint: "/people/payroll-runs", columns: [c("period", "Period"), c("gross_minor", "Gross", "money"), c("net_minor", "Net", "money"), c("status", "Status", "status")] },
  { slug: "transport", label: "Transport", group: "Campus", features: ["campus.transport"], permissions: ["campus.transport.read"], workspace: true,
    endpoint: "/campus/transport/routes", columns: [c("code", "Route"), c("name", "Name"), c("capacity", "Capacity"), c("status", "Status", "status")] },
  { slug: "gate", label: "Gate & visitors", group: "Campus", features: ["campus.gate"], permissions: ["campus.gate.read"], workspace: true,
    endpoint: "/campus/gate/log", columns: [c("subject", "Who"), c("kind", "Event"), c("outcome", "Outcome", "status"), c("at", "When", "date")] },
  { slug: "cctv", label: "CCTV", group: "Campus", features: ["campus.cctv"], permissions: ["campus.cctv.read"] },
  { slug: "post-register", label: "Post register", group: "Campus", features: ["campus.postal"], permissions: ["campus.postal.read"] },
  { slug: "library", label: "Library", group: "Campus", features: ["campus.library"], permissions: ["campus.library.read"], workspace: true,
    endpoint: "/campus/library/books", columns: [c("title", "Title"), c("isbn", "ISBN"), c("copies", "Copies")] },
  { slug: "hostel", label: "Hostel", group: "Campus", features: ["campus.hostel"], permissions: ["campus.hostel.read"], workspace: true,
    endpoint: "/campus/hostel/occupancy", columns: [c("building", "Building"), c("room", "Room"), c("bed", "Bed"), c("gender_policy", "Policy"), c("status", "Status", "status")] },
  { slug: "clinic", label: "Clinic", group: "Campus", features: ["student.health", "student.counselling"], permissions: ["students.health.read", "students.counselling.read"], workspace: true,
    description: "Clinic day book, student health records and counselling notes (restricted roles)." },
  { slug: "checkups", label: "Health checkups", group: "Campus", features: ["student.health"], permissions: ["students.health.read"] },
  { slug: "canteen", label: "Canteen counter", group: "Campus", features: ["campus.canteen"], permissions: ["campus.canteen.read"] },
  { slug: "inventory", label: "Inventory & procurement", group: "Campus", features: ["campus.inventory"], permissions: ["campus.inventory.read"], workspace: true,
    endpoint: "/campus/inventory/items", columns: [c("code", "Code"), c("name", "Item"), c("stock_qty", "In stock")] },
  { slug: "labs", label: "Labs", group: "Campus", features: ["campus.labs"], permissions: ["campus.lab.read"] },
  { slug: "assets", label: "Asset register", group: "Campus", features: ["campus.inventory"], permissions: ["campus.inventory.read"] },
  { slug: "facilities", label: "Facilities & maintenance", group: "Campus", features: ["campus.facilities", "campus.maintenance", "campus.lost_found"], permissions: ["campus.facility.read", "campus.maintenance.read", "campus.lost_found.read"], workspace: true,
    endpoint: "/campus/facilities/resources", columns: [c("name", "Resource"), c("kind", "Type"), c("capacity", "Capacity")] },
  { slug: "events", label: "Events & sports", group: "Campus", features: ["campus.events", "campus.sports"], permissions: ["campus.event.read"], workspace: true,
    endpoint: "/campus/events", columns: [c("title", "Event"), c("starts_at", "Starts", "date"), c("status", "Status", "status")] },
  { slug: "placements", label: "Placements", group: "Career", features: ["career.placements"], permissions: ["career.placement.read"], workspace: true, edition: "college",
    endpoint: "/career/drives", columns: [c("role_title", "Role"), c("drive_date", "Drive date", "date"), c("ctc_minor", "CTC", "money"), c("status", "Status", "status")] },
  { slug: "research", label: "Research & OBE", group: "Career", features: ["career.research", "academics.obe"], permissions: ["career.research.read", "academics.obe.read"], workspace: true, edition: "college",
    endpoint: "/career/research", columns: [c("title", "Project"), c("status", "Status", "status")] },
  { slug: "studios", label: "Studios", group: "Studios", features: ["studio.forms", "studio.workflow", "studio.reports", "studio.website"], permissions: ["studio.form.read", "studio.workflow.read", "studio.report.read", "studio.website.read"], workspace: true,
    endpoint: "/workflows", columns: [c("name", "Workflow"), c("key", "Key"), c("domain", "Domain")] },
  { slug: "reports", label: "Reports", group: "Studios", features: ["studio.reports"], permissions: ["studio.report.read"], workspace: true,
    endpoint: "/reports/definitions", columns: [c("name", "Report"), c("dataset", "Dataset"), c("current_version", "Version")] },
  { slug: "migration", label: "Migration Centre", group: "Migration", features: ["migration.core"], permissions: ["migration.project.read"], workspace: true,
    endpoint: "/migration/projects", columns: [c("name", "Project"), c("source_system", "Source"), c("quality_score", "Quality"), c("status", "Status", "status")] },
  { slug: "birthdays", label: "Birthdays", group: "Connect", features: ["connect.birthdays"], permissions: ["connect.birthday.read"] },
  { slug: "imports", label: "Data imports", group: "Settings", features: ["people.hr", "finance.fees"], permissions: ["people.employee.create", "finance.invoice.create", "finance.invoice.approve"] },
  { slug: "connect", label: "Notices & messages", group: "Connect", features: ["connect.email", "connect.sms", "connect.whatsapp", "connect.helpdesk"], permissions: ["connect.notice.read", "connect.message.read"], workspace: true,
    endpoint: "/connect/notices", columns: [c("title", "Notice"), c("audience", "Audience"), c("publish_at", "Publish", "date"), c("expires_at", "Expires", "date")] },
  { slug: "helpdesk", label: "Helpdesk", group: "Connect", features: ["connect.helpdesk"], permissions: ["connect.ticket.read"], workspace: true,
    endpoint: "/connect/tickets", columns: [c("subject", "Subject"), c("status", "Status", "status"), c("created_at", "Opened", "date")] },
  { slug: "help", label: "Help and how-to", group: "Connect", features: ["connect.kb"], permissions: ["connect.kb.read"] },
  { slug: "kokila", label: "Kokila assistant", group: "Connect", features: ["ai.kokila"], permissions: ["ai.assistant.use"], workspace: true,
    endpoint: "/ai/kokila/calls", columns: [c("tool", "Tool"), c("outcome", "Outcome", "status"), c("at", "When", "date")] },
];

export const GROUP_ORDER = ["Overview", "Students", "Admissions", "Academics", "Exams", "Learning", "Finance", "Documents", "People", "Campus", "Career", "Studios", "Migration", "Connect", "Settings"];

export function routeBySlug(slug: string): ModuleRoute | undefined {
  return MODULE_ROUTES.find((r) => r.slug === slug);
}
