"use client";

import { useState, type ReactNode } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { SetupForm, type SetupField } from "@/components/app/SetupForm";
import { PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatMinor } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Year = { id: string; code: string; start_date: string; end_date: string; status: string };
type Term = { id: string; academic_year_id: string; name: string; start_date: string; end_date: string };
type Campus = { id: string; code: string; name: string };
type Structure = {
  edition: string;
  grades: { id: string; code: string; name: string; ordinal: number; board: string | null }[];
  departments: { id: string; code: string; name: string }[];
  programs: { id: string; code: string; name: string; department_id: string; semesters: number; credits_required: number }[];
  subjects: { id: string; code: string; name: string; credits: number; kind: string; grade_id: string | null; program_id: string | null; semester: number | null }[];
};
type Room = { id: string; code: string; capacity: number; kind: string };
type FeeHead = { id: string; code: string; name: string; category: string; income_account: string; refundable: boolean; priority: number };
type FeeVersion = { id: string; version_no: number; status: string; total_minor: number; lines: { fee_head: string; amount_minor: number; due_date?: string | null }[] };
type FeeTemplate = { id: string; code: string; name: string; academic_year_id: string; versions: FeeVersion[] };
type Designation = { id: string; code: string; name: string };
type Employee = { id: string; employee_no: string; full_name: string; status: string };
type SalaryVersion = { version_no: number; effective_from: string; components: { code: string; name: string; kind: string; amount_minor: number }[] };
type Vehicle = { id: string; registration_no: string; capacity: number; status: string; compliance_alerts: string[] };
type Driver = { id: string; full_name: string; licence_valid_until: string | null; licence_alert: boolean };
type BusRoute = { id: string; code: string; name: string; vehicle: string | null; stops: { name: string; pickup_time: string | null }[] };
type Bed = { bed_id: string; building: string; room: string; bed: string; status: string; student: string | null };
type MessPlan = { id: string; name: string; monthly_fee_minor: number; meals: string[]; subscribers: number };

type Can = (feature: string, permission: string) => boolean;

function useCan(): Can {
  const { caps } = useSession();
  return (feature, permission) => caps?.features[feature]?.state === "enabled" && !!caps?.permissions.includes(permission);
}

function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">{caption}</caption>
      <thead><tr>{head.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
  );
}

function Loaded<T>({ q, empty, children }: { q: { data: T | null; error: unknown; loading: boolean; reload: () => void }; empty: string; children: (d: T) => ReactNode }) {
  if (q.loading) return <LoadingState />;
  if (q.error) return <ApiErrorView error={q.error} onRetry={q.reload} />;
  const d = q.data as T;
  if (!d || (Array.isArray(d) && d.length === 0)) return <EmptyState title={empty} />;
  return <>{children(d)}</>;
}

const opts = <T,>(rows: T[] | null | undefined, value: (r: T) => string, label: (r: T) => string) =>
  (rows ?? []).map((r) => ({ value: value(r), label: label(r) }));

/* ---------------------------------------------------------------- guide (progress) */

type Step = { id: string; tab: string; label: string; done: boolean | null; hint: string };

function Guide({ steps, onOpen }: { steps: Step[]; onOpen: (tab: string) => void }) {
  const known = steps.filter((s) => s.done !== null);
  const done = known.filter((s) => s.done).length;
  return (
    <section className="stack" aria-labelledby="guide-title">
      <h2 className="h4" id="guide-title">Setup progress: {done} of {known.length} done</h2>
      <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={known.length} aria-valuenow={done} aria-label="Setup progress">
        <span style={{ width: `${known.length ? (100 * done) / known.length : 0}%` }} />
      </div>
      <ol className="item-list">
        {steps.map((s) => (
          <li key={s.id} className="item">
            <span aria-hidden="true">{s.done === null ? "–" : s.done ? "✓" : "○"}</span>{" "}
            <strong>{s.label}</strong> <span className="meta">{s.done === null ? "Not available for your role or plan" : s.hint}</span>{" "}
            {s.done !== null && <button type="button" className="btn btn-ghost btn-sm" onClick={() => onOpen(s.tab)}>{s.done ? "Review" : "Set up"}</button>}
          </li>
        ))}
      </ol>
    </section>
  );
}

/* ---------------------------------------------------------------- academic year */

function YearTab({ can }: { can: Can }) {
  const years = useApi<Year[]>("/academics/years");
  const terms = useApi<Term[]>("/academics/terms");
  const admin = can("academics.structure", "academics.structure.administer");
  const yearName = new Map((years.data ?? []).map((y) => [y.id, y.code]));
  return (
    <div className="stack">
      <Loaded q={years} empty="No academic years yet">{(d) => (
        <Table caption="Academic years" head={["Year", "Starts", "Ends", "Status"]}>
          {d.map((y) => <tr key={y.id}><td>{y.code}</td><td>{formatDate(y.start_date)}</td><td>{formatDate(y.end_date)}</td><td><StatusBadge status={y.status} /></td></tr>)}
        </Table>)}
      </Loaded>
      {admin && <SetupForm id="year" title="Add an academic year" endpoint="/academics/years" onDone={years.reload} fields={[
        { name: "code", label: "Year", required: true, placeholder: "2027-28", hint: "Format YYYY-YY" },
        { name: "start_date", label: "Starts", kind: "date", required: true },
        { name: "end_date", label: "Ends", kind: "date", required: true },
      ]} />}
      <h3 className="h4">Terms</h3>
      <Loaded q={terms} empty="No terms yet">{(d) => (
        <Table caption="Terms" head={["Year", "Term", "Starts", "Ends"]}>
          {d.map((t) => <tr key={t.id}><td>{yearName.get(t.academic_year_id) ?? "—"}</td><td>{t.name}</td><td>{formatDate(t.start_date)}</td><td>{formatDate(t.end_date)}</td></tr>)}
        </Table>)}
      </Loaded>
      {admin && years.data?.length ? <SetupForm id="term" title="Add a term" endpoint="/academics/terms" onDone={terms.reload} fields={[
        { name: "academic_year_id", label: "Year", kind: "select", required: true, options: opts(years.data, (y) => y.id, (y) => y.code) },
        { name: "name", label: "Term name", required: true, placeholder: "Term 1" },
        { name: "start_date", label: "Starts", kind: "date", required: true },
        { name: "end_date", label: "Ends", kind: "date", required: true },
      ]} /> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- classes / programmes and subjects */

function ClassesTab({ can, college }: { can: Can; college: boolean }) {
  const s = useApi<Structure>("/academics/structure");
  const admin = can("academics.structure", "academics.structure.administer");
  return (
    <Loaded q={s} empty="Nothing set up yet">{(d) => (
      <div className="stack">
        {!college && <>
          <h3 className="h4">Classes</h3>
          {d.grades.length ? <Table caption="Classes" head={["Order", "Code", "Name", "Board"]}>
            {d.grades.map((g) => <tr key={g.id}><td>{g.ordinal}</td><td>{g.code}</td><td>{g.name}</td><td>{g.board ?? "—"}</td></tr>)}
          </Table> : <EmptyState title="No classes yet" />}
          {admin && <SetupForm id="grade" title="Add a class" endpoint="/academics/grades" onDone={s.reload} fields={[
            { name: "code", label: "Code", required: true, placeholder: "C9" },
            { name: "name", label: "Name", required: true, placeholder: "Class 9" },
            { name: "ordinal", label: "Order", kind: "number", required: true, hint: "0 for pre-primary, 1 for Class 1, and so on" },
            { name: "board", label: "Board", kind: "select", options: ["CBSE", "ICSE", "STATE", "IB", "OTHER"].map((b) => ({ value: b, label: b })) },
          ]} />}
        </>}
        {college && <>
          <h3 className="h4">Departments</h3>
          {d.departments.length ? <Table caption="Departments" head={["Code", "Name"]}>
            {d.departments.map((x) => <tr key={x.id}><td>{x.code}</td><td>{x.name}</td></tr>)}
          </Table> : <EmptyState title="No departments yet" />}
          {admin && <SetupForm id="dept" title="Add a department" endpoint="/academics/departments" onDone={s.reload} fields={[
            { name: "code", label: "Code", required: true, placeholder: "CSE" },
            { name: "name", label: "Name", required: true, placeholder: "Computer Science and Engineering" },
          ]} />}
          <h3 className="h4">Programmes</h3>
          {d.programs.length ? <Table caption="Programmes" head={["Code", "Name", "Semesters", "Credits to graduate"]}>
            {d.programs.map((p) => <tr key={p.id}><td>{p.code}</td><td>{p.name}</td><td>{p.semesters}</td><td>{p.credits_required}</td></tr>)}
          </Table> : <EmptyState title="No programmes yet" />}
          {admin && d.departments.length > 0 && <SetupForm id="prog" title="Add a programme" endpoint="/academics/programs" onDone={s.reload} fields={[
            { name: "department_id", label: "Department", kind: "select", required: true, options: opts(d.departments, (x) => x.id, (x) => x.name) },
            { name: "code", label: "Code", required: true, placeholder: "BTECH-CSE" },
            { name: "name", label: "Name", required: true },
            { name: "degree", label: "Degree", required: true, placeholder: "B.Tech" },
            { name: "semesters", label: "Semesters", kind: "number", required: true, defaultValue: 8 },
            { name: "credits_required", label: "Credits to graduate", kind: "number", required: true, defaultValue: 160 },
          ]} />}
        </>}
        <h3 className="h4">Subjects</h3>
        {d.subjects.length ? <Table caption="Subjects" head={["Code", "Name", college ? "Programme · semester" : "Class", "Type", "Credits"]}>
          {d.subjects.map((x) => {
            const where = college ? `${d.programs.find((p) => p.id === x.program_id)?.code ?? "—"}${x.semester ? ` · Sem ${x.semester}` : ""}` : d.grades.find((g) => g.id === x.grade_id)?.name ?? "—";
            return <tr key={x.id}><td>{x.code}</td><td>{x.name}</td><td>{where}</td><td>{x.kind}</td><td>{x.credits}</td></tr>;
          })}
        </Table> : <EmptyState title="No subjects yet" />}
        {admin && <SetupForm id="subject" title="Add a subject" endpoint="/academics/subjects" onDone={s.reload} fields={[
          { name: "code", label: "Code", required: true, placeholder: college ? "CS301" : "SCI9" },
          { name: "name", label: "Name", required: true },
          ...(college
            ? [{ name: "program_id", label: "Programme", kind: "select", options: opts(d.programs, (p) => p.id, (p) => p.name) },
               { name: "semester", label: "Semester", kind: "number" },
               { name: "credits", label: "Credits", kind: "number", defaultValue: 4 }] as SetupField[]
            : [{ name: "grade_id", label: "Class", kind: "select", options: opts(d.grades, (g) => g.id, (g) => g.name) }] as SetupField[]),
          { name: "kind", label: "Type", kind: "select", required: true, options: [{ value: "theory", label: "Theory" }, { value: "practical", label: "Practical" }, { value: "elective", label: "Elective" }] },
        ]} />}
      </div>
    )}</Loaded>
  );
}

function RoomsTab({ can }: { can: Can }) {
  const rooms = useApi<Room[]>("/academics/rooms");
  const campuses = useApi<Campus[]>("/institution/campuses");
  const admin = can("academics.timetable", "academics.timetable.administer");
  return (
    <div className="stack">
      <Loaded q={rooms} empty="No rooms yet">{(d) => (
        <Table caption="Rooms" head={["Room", "Type", "Seats"]}>{d.map((r) => <tr key={r.id}><td>{r.code}</td><td>{r.kind}</td><td>{r.capacity}</td></tr>)}</Table>)}
      </Loaded>
      {admin && campuses.data?.length ? <SetupForm id="room" title="Add a room" endpoint="/academics/rooms" onDone={rooms.reload} fields={[
        { name: "campus_id", label: "Campus", kind: "select", required: true, options: opts(campuses.data, (c) => c.id, (c) => c.name) },
        { name: "code", label: "Room", required: true, placeholder: "B-204" },
        { name: "kind", label: "Type", kind: "select", required: true, options: [{ value: "classroom", label: "Classroom" }, { value: "lab", label: "Lab" }, { value: "hall", label: "Hall" }] },
        { name: "capacity", label: "Seats", kind: "number", required: true, defaultValue: 40 },
      ]} /> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- fees */

function FeesTab({ can }: { can: Can }) {
  const heads = useApi<FeeHead[]>("/finance/fee-heads");
  const templates = useApi<FeeTemplate[]>("/finance/fee-templates");
  const years = useApi<Year[]>("/academics/years");
  const s = useApi<Structure>("/academics/structure");
  const admin = can("finance.fees", "finance.fee.administer");
  const [err, setErr] = useState<unknown>(null);
  async function publish(v: FeeVersion) {
    setErr(null);
    try { await api(`/finance/fee-template-versions/${v.id}/publish`, { body: {} }); templates.reload(); } catch (x) { setErr(x); }
  }
  const college = s.data?.edition === "college";
  return (
    <div className="stack">
      <h3 className="h4">Fee heads</h3>
      <Loaded q={heads} empty="No fee heads yet">{(d) => (
        <Table caption="Fee heads" head={["Code", "Name", "Category", "Income account", "Refundable", "Collection order"]}>
          {d.map((h) => <tr key={h.id}><td>{h.code}</td><td>{h.name}</td><td>{h.category}</td><td>{h.income_account}</td><td>{h.refundable ? "Yes" : "No"}</td><td>{h.priority}</td></tr>)}
        </Table>)}
      </Loaded>
      {admin && <SetupForm id="feehead" title="Add a fee head" endpoint="/finance/fee-heads" onDone={heads.reload} fields={[
        { name: "code", label: "Code", required: true, upper: true, placeholder: "LAB", hint: "Capital letters, digits and _" },
        { name: "name", label: "Name", required: true, placeholder: "Lab fee" },
        { name: "category", label: "Category", placeholder: "academic" },
        { name: "income_account", label: "Income account", placeholder: "4000", hint: "4-digit ledger account" },
        { name: "priority", label: "Collection order", kind: "number", defaultValue: 100, hint: "Lower is collected first" },
        { name: "refundable", label: "Refundable", kind: "checkbox" },
      ]} />}
      <h3 className="h4">Fee plans</h3>
      {err ? <ApiErrorView error={err} /> : null}
      <Loaded q={templates} empty="No fee plans yet">{(d) => (
        <Table caption="Fee plans" head={["Plan", "Year", "Latest version", "Total per student", "Status", ""]}>
          {d.map((t) => {
            const v = t.versions[t.versions.length - 1];
            return <tr key={t.id}><td>{t.code} · {t.name}</td><td>{years.data?.find((y) => y.id === t.academic_year_id)?.code ?? "—"}</td>
              <td>v{v?.version_no}</td><td>{v ? formatMinor(v.total_minor) : "—"}</td><td><StatusBadge status={v?.status} /></td>
              <td>{admin && v?.status === "draft" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => publish(v)}>Publish</button>}</td></tr>;
          })}
        </Table>)}
      </Loaded>
      {admin && years.data?.length && heads.data?.length ? <SetupForm id="feeplan" title="Create a fee plan" endpoint="/finance/fee-templates" submitLabel="Create draft"
        onDone={templates.reload}
        fields={[
          { name: "code", label: "Code", required: true, upper: true, placeholder: "C9-2027" },
          { name: "name", label: "Name", required: true, placeholder: "Class 9 annual fees" },
          { name: "academic_year_id", label: "Year", kind: "select", required: true, options: opts(years.data, (y) => y.id, (y) => y.code) },
          college
            ? { name: "program_id", label: "Programme", kind: "select", options: opts(s.data?.programs, (p) => p.id, (p) => p.name) }
            : { name: "grade_id", label: "Class", kind: "select", options: opts(s.data?.grades, (g) => g.id, (g) => g.name) },
        ]}
        rows={{ name: "lines", label: "Instalments (one row per fee head and due date)", addLabel: "Add instalment", min: 1, fields: [
          { name: "fee_head", label: "Fee head", kind: "select", required: true, options: opts(heads.data, (h) => h.code, (h) => h.name) },
          { name: "description", label: "Description", placeholder: "Term 1 tuition" },
          { name: "amount_minor", label: "Amount (₹)", kind: "money", required: true },
          { name: "due_date", label: "Due", kind: "date" },
        ] }} /> : null}
      {admin && <p className="meta">A new plan starts as a draft. Publish it before raising invoices; a published plan cannot be edited, so changes become a new version.</p>}
    </div>
  );
}

/* ---------------------------------------------------------------- staff and salaries */

function StaffTab({ can }: { can: Can }) {
  const desig = useApi<Designation[]>("/people/designations");
  const emps = useApi<Employee[]>("/people/employees");
  const campuses = useApi<Campus[]>("/institution/campuses");
  const canEmp = can("people.hr", "people.employee.create");
  const canSalary = can("people.payroll", "people.salary.administer");
  const [pick, setPick] = useState("");
  return (
    <div className="stack">
      <h3 className="h4">Designations</h3>
      <Loaded q={desig} empty="No designations yet">{(d) => (
        <Table caption="Designations" head={["Code", "Name"]}>{d.map((x) => <tr key={x.id}><td>{x.code}</td><td>{x.name}</td></tr>)}</Table>)}
      </Loaded>
      {canEmp && <SetupForm id="desig" title="Add a designation" endpoint="/people/designations" onDone={desig.reload} fields={[
        { name: "code", label: "Code", required: true, placeholder: "TGT" },
        { name: "name", label: "Name", required: true, placeholder: "Trained Graduate Teacher" },
      ]} />}
      <h3 className="h4">Staff records</h3>
      <Loaded q={emps} empty="No staff records yet">{(d) => (
        <Table caption="Staff" head={["Number", "Name", "Status"]}>{d.map((e) => <tr key={e.id}><td>{e.employee_no}</td><td>{e.full_name}</td><td><StatusBadge status={e.status} /></td></tr>)}</Table>)}
      </Loaded>
      {canEmp && <SetupForm id="emp" title="Add a staff record" endpoint="/people/employees" onDone={emps.reload} fields={[
        { name: "employee_no", label: "Staff number", required: true, placeholder: "EMP-101" },
        { name: "full_name", label: "Full name", required: true },
        { name: "designation_id", label: "Designation", kind: "select", options: opts(desig.data, (x) => x.id, (x) => x.name) },
        { name: "campus_id", label: "Campus", kind: "select", options: opts(campuses.data, (c) => c.id, (c) => c.name) },
        { name: "join_date", label: "Joined", kind: "date", required: true },
        { name: "annual_leave_days", label: "Annual leave days", kind: "number", defaultValue: 12 },
      ]} />}
      {canSalary && emps.data?.length ? (
        <section className="stack" aria-labelledby="salary-title">
          <h3 className="h4" id="salary-title">Salary structure</h3>
          <div className="filter-bar">
            <label htmlFor="sal-emp">Staff member</label>
            <select id="sal-emp" className="select" style={{ width: "auto" }} value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">Choose…</option>
              {emps.data.map((e) => <option key={e.id} value={e.id}>{e.full_name} ({e.employee_no})</option>)}
            </select>
          </div>
          {pick && <Salary key={pick} employeeId={pick} />}
        </section>
      ) : null}
    </div>
  );
}

function Salary({ employeeId }: { employeeId: string }) {
  const versions = useApi<SalaryVersion[]>(`/people/employees/${employeeId}/salary`);
  const last = versions.data?.[versions.data.length - 1];
  return (
    <div className="stack">
      {versions.loading ? <LoadingState /> : versions.error ? <ApiErrorView error={versions.error} /> : !last ? <p className="meta">No salary structure yet.</p> : (
        <Table caption="Current salary structure" head={["Component", "Type", "Monthly amount"]}>
          {last.components.map((c) => <tr key={c.code}><td>{c.name} <span className="meta">{c.code}</span></td><td>{c.kind}</td><td>{formatMinor(c.amount_minor)}</td></tr>)}
        </Table>
      )}
      {last && <p className="meta">Version {last.version_no}, effective {formatDate(last.effective_from)}. Saving below creates a new version; earlier payslips keep the old one.</p>}
      <SetupForm id={`sal-${employeeId}`} title={last ? "New salary version" : "Set salary"} endpoint={`/people/employees/${employeeId}/salary-structures`}
        onDone={versions.reload} submitLabel="Save structure"
        fields={[{ name: "effective_from", label: "Effective from", kind: "date", required: true }]}
        rows={{ name: "components", label: "Components (BASIC earning is required)", addLabel: "Add component", min: 1, fields: [
          { name: "code", label: "Code", required: true, upper: true, defaultValue: "BASIC" },
          { name: "name", label: "Name", required: true, defaultValue: "Basic pay" },
          { name: "kind", label: "Type", kind: "select", required: true, options: [{ value: "earning", label: "Earning" }, { value: "deduction", label: "Deduction" }] },
          { name: "amount_minor", label: "Monthly amount (₹)", kind: "money", required: true },
        ] }} />
    </div>
  );
}

/* ---------------------------------------------------------------- transport */

function TransportTab() {
  const vehicles = useApi<Vehicle[]>("/campus/transport/vehicles");
  const drivers = useApi<Driver[]>("/campus/transport/drivers");
  const routes = useApi<BusRoute[]>("/campus/transport/routes");
  const campuses = useApi<Campus[]>("/institution/campuses");
  return (
    <div className="stack">
      <h3 className="h4">Vehicles</h3>
      <Loaded q={vehicles} empty="No vehicles yet">{(d) => (
        <Table caption="Vehicles" head={["Registration", "Seats", "Compliance"]}>
          {d.map((v) => <tr key={v.id}><td>{v.registration_no}</td><td>{v.capacity}</td><td>{v.compliance_alerts.length ? `Check ${v.compliance_alerts.join(" and ")}` : "OK"}</td></tr>)}
        </Table>)}
      </Loaded>
      <SetupForm id="vehicle" title="Add a vehicle" endpoint="/campus/transport/vehicles" onDone={vehicles.reload} fields={[
        { name: "registration_no", label: "Registration number", required: true, upper: true, placeholder: "TS09AB1234" },
        { name: "capacity", label: "Seats", kind: "number", required: true, defaultValue: 40 },
        { name: "fitness_valid_until", label: "Fitness certificate valid until", kind: "date" },
        { name: "insurance_valid_until", label: "Insurance valid until", kind: "date" },
      ]} />
      <h3 className="h4">Drivers</h3>
      <Loaded q={drivers} empty="No drivers yet">{(d) => (
        <Table caption="Drivers" head={["Name", "Licence valid until"]}>
          {d.map((x) => <tr key={x.id} className={x.licence_alert ? "row-warn" : undefined}><td>{x.full_name}</td><td>{x.licence_valid_until ? formatDate(x.licence_valid_until) : "Not recorded"}</td></tr>)}
        </Table>)}
      </Loaded>
      <SetupForm id="driver" title="Add a driver" endpoint="/campus/transport/drivers" onDone={drivers.reload} fields={[
        { name: "full_name", label: "Full name", required: true },
        { name: "phone", label: "Phone" },
        { name: "licence_last4", label: "Licence number (last 4)", hint: "Only the last four characters are stored" },
        { name: "licence_valid_until", label: "Licence valid until", kind: "date" },
      ]} />
      <h3 className="h4">Bus routes</h3>
      <Loaded q={routes} empty="No routes yet">{(d) => (
        <Table caption="Bus routes" head={["Route", "Vehicle", "Stops"]}>
          {d.map((r) => <tr key={r.id}><td>{r.code} · {r.name}</td><td>{r.vehicle ?? "—"}</td><td>{r.stops.map((s) => s.name).join(" → ") || "—"}</td></tr>)}
        </Table>)}
      </Loaded>
      {campuses.data?.length ? <SetupForm id="route" title="Add a route" endpoint="/campus/transport/routes" onDone={routes.reload}
        fields={[
          { name: "campus_id", label: "Campus", kind: "select", required: true, options: opts(campuses.data, (c) => c.id, (c) => c.name) },
          { name: "code", label: "Route code", required: true, upper: true, placeholder: "R4" },
          { name: "name", label: "Name", required: true, placeholder: "Kondapur loop" },
          { name: "vehicle_id", label: "Vehicle", kind: "select", options: opts(vehicles.data, (v) => v.id, (v) => v.registration_no) },
          { name: "driver_id", label: "Driver", kind: "select", options: opts(drivers.data, (x) => x.id, (x) => x.full_name) },
          { name: "attendant_name", label: "Attendant" },
        ]}
        rows={{ name: "stops", label: "Stops in order", addLabel: "Add stop", min: 1, fields: [
          { name: "sequence", label: "Order", kind: "number", required: true, defaultValue: 1 },
          { name: "name", label: "Stop", required: true },
          { name: "pickup_time", label: "Pickup time", kind: "time" },
        ] }} /> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- hostel */

function HostelTab({ can }: { can: Can }) {
  const beds = useApi<Bed[]>("/campus/hostel/occupancy");
  const mess = useApi<MessPlan[]>(can("campus.mess", "campus.hostel.read") ? "/campus/hostel/mess/plans" : null);
  const rooms = new Map<string, Bed[]>();
  for (const b of beds.data ?? []) rooms.set(`${b.building} · ${b.room}`, [...(rooms.get(`${b.building} · ${b.room}`) ?? []), b]);
  return (
    <div className="stack">
      <h3 className="h4">Rooms and beds</h3>
      <Loaded q={beds} empty="No hostel rooms yet">{() => (
        <Table caption="Hostel rooms" head={["Room", "Beds", "Occupied"]}>
          {[...rooms.entries()].map(([k, bs]) => <tr key={k}><td>{k}</td><td>{bs.map((b) => b.bed).join(", ")}</td><td>{bs.filter((b) => b.student).length} of {bs.length}</td></tr>)}
        </Table>)}
      </Loaded>
      <SetupForm id="hroom" title="Add a room" endpoint="/campus/hostel/rooms" onDone={beds.reload} fields={[
        { name: "building", label: "Building", required: true, placeholder: "Block A" },
        { name: "code", label: "Room", required: true, placeholder: "A-101" },
        { name: "beds", label: "Beds", kind: "list", required: true, placeholder: "A-101-1, A-101-2", hint: "Bed codes separated by commas" },
        { name: "gender_policy", label: "Residents", kind: "select", required: true, options: [{ value: "any", label: "Any" }, { value: "female", label: "Female" }, { value: "male", label: "Male" }] },
        { name: "accessible", label: "Wheelchair accessible", kind: "checkbox" },
      ]} />
      {can("campus.mess", "campus.hostel.administer") && <>
        <h3 className="h4">Mess plans</h3>
        <Loaded q={mess} empty="No mess plans yet">{(d) => (
          <Table caption="Mess plans" head={["Plan", "Meals", "Monthly fee", "Residents"]}>
            {d.map((p) => <tr key={p.id}><td>{p.name}</td><td>{p.meals.join(", ")}</td><td>{formatMinor(p.monthly_fee_minor)}</td><td>{p.subscribers}</td></tr>)}
          </Table>)}
        </Loaded>
        <SetupForm id="mess" title="Add a mess plan" endpoint="/campus/hostel/mess/plans" onDone={mess.reload} fields={[
          { name: "name", label: "Plan", required: true, placeholder: "Veg full board" },
          { name: "meals", label: "Meals", kind: "list", placeholder: "breakfast, lunch, dinner" },
          { name: "monthly_fee_minor", label: "Monthly fee (₹)", kind: "money", required: true },
        ]} />
      </>}
    </div>
  );
}

/* ---------------------------------------------------------------- page */

function Setup() {
  const { me } = useSession();
  const can = useCan();
  const college = me.tenant?.edition === "college";
  const canStructure = can("academics.structure", "academics.structure.read");
  const years = useApi<Year[]>(canStructure ? "/academics/years" : null);
  const s = useApi<Structure>(canStructure ? "/academics/structure" : null);
  const rooms = useApi<Room[]>(can("academics.timetable", "academics.timetable.read") ? "/academics/rooms" : null);
  const heads = useApi<FeeHead[]>(can("finance.fees", "finance.fee.read") ? "/finance/fee-heads" : null);
  const plans = useApi<FeeTemplate[]>(can("finance.fees", "finance.fee.read") ? "/finance/fee-templates" : null);
  const emps = useApi<Employee[]>(can("people.hr", "people.employee.read") ? "/people/employees" : null);
  const routes = useApi<BusRoute[]>(can("campus.transport", "campus.transport.administer") ? "/campus/transport/routes" : null);
  const beds = useApi<Bed[]>(can("campus.hostel", "campus.hostel.administer") ? "/campus/hostel/occupancy" : null);
  const has = <T,>(q: { data: T[] | null }, ok: boolean, pred: (d: T[]) => boolean = (d) => d.length > 0) => (ok ? (q.data ? pred(q.data) : false) : null);
  const steps: Step[] = [
    { id: "year", tab: "year", label: "Academic year and terms", done: has(years, canStructure), hint: "Dates every module works from" },
    { id: "classes", tab: "classes", label: college ? "Departments and programmes" : "Classes", done: canStructure ? (s.data ? (college ? s.data.programs.length > 0 : s.data.grades.length > 0) : false) : null, hint: college ? "Programmes decide semesters and credits" : "Pre-primary to Class 12" },
    { id: "subjects", tab: "classes", label: "Subjects", done: canStructure ? !!s.data?.subjects.length : null, hint: "Used by timetables, marks and courses" },
    { id: "rooms", tab: "rooms", label: "Rooms and labs", done: has(rooms, can("academics.timetable", "academics.timetable.read")), hint: "Needed for timetables and exam seating" },
    { id: "heads", tab: "fees", label: "Fee heads", done: has(heads, can("finance.fees", "finance.fee.read")), hint: "Tuition, transport, exam and so on" },
    { id: "plans", tab: "fees", label: "Published fee plan", done: has(plans, can("finance.fees", "finance.fee.read"), (d) => d.some((t) => t.versions.some((v) => v.status === "published"))), hint: "Instalments and due dates per class" },
    { id: "staff", tab: "staff", label: "Staff records and salaries", done: has(emps, can("people.hr", "people.employee.read")), hint: "Payroll and timetables use these" },
    { id: "transport", tab: "transport", label: "Bus routes", done: has(routes, can("campus.transport", "campus.transport.administer")), hint: "Vehicles, drivers and stops" },
    { id: "hostel", tab: "hostel", label: "Hostel rooms", done: has(beds, can("campus.hostel", "campus.hostel.administer")), hint: "Rooms, beds and mess plans" },
  ];
  const tabs = [
    { id: "guide", label: "Progress" },
    ...(canStructure ? [{ id: "year", label: "Academic year" }, { id: "classes", label: college ? "Programmes & subjects" : "Classes & subjects" }] : []),
    ...(can("academics.timetable", "academics.timetable.read") ? [{ id: "rooms", label: "Rooms" }] : []),
    ...(can("finance.fees", "finance.fee.read") ? [{ id: "fees", label: "Fees" }] : []),
    ...(can("people.hr", "people.employee.read") ? [{ id: "staff", label: "Staff & salaries" }] : []),
    ...(can("campus.transport", "campus.transport.administer") ? [{ id: "transport", label: "Transport" }] : []),
    ...(can("campus.hostel", "campus.hostel.administer") ? [{ id: "hostel", label: "Hostel" }] : []),
  ];
  const [tab, setTab] = useState("guide");
  const open = (t: string) => { setTab(t); [years, s, rooms, heads, plans, emps, routes, beds].forEach((q) => q.reload()); };
  return (
    <>
      <PageHead title="Setup guide" crumbs={[{ href: "/app", label: "Home" }, { label: "Setup guide" }]}>
        <p className="muted">Set up your {college ? "college" : "school"} step by step: the year, {college ? "programmes" : "classes"} and subjects, rooms, fees, staff, transport and hostel. Each step shows what is already in place.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={open} label="Setup sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "guide" && <Guide steps={steps} onOpen={open} />}
        {tab === "year" && <YearTab can={can} />}
        {tab === "classes" && <ClassesTab can={can} college={college} />}
        {tab === "rooms" && <RoomsTab can={can} />}
        {tab === "fees" && <FeesTab can={can} />}
        {tab === "staff" && <StaffTab can={can} />}
        {tab === "transport" && <TransportTab />}
        {tab === "hostel" && <HostelTab can={can} />}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="setup"><Setup /></ModuleGate>;
}
