"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { use, useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ApprovalTimeline, ConfirmDialog, ErrorSummary, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { formatDate, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { fieldErrors, useApi } from "@/lib/useApi";

type Student = {
  id: string; admission_no: string; full_name: string; first_name: string; last_name: string; status: string; is_adult: boolean; version: number; campus_id?: string;
  date_of_birth?: string | null; gender?: string | null; house?: string | null; blood_group?: string | null; address?: string | null;
  guardian_visibility?: string | null; enrollments?: { id: string; section: string; semester: number | null; roll_no: string | null; status: string }[];
};
type Ev = { kind: string; detail: Record<string, unknown> | null; reason: string | null; at: string };
type Guardian = { id: string; full_name: string; relationship: string; phone: string | null; can_pay: boolean; is_primary: boolean; verified: boolean; has_email?: boolean; account?: "none" | "invited" | "active" };
type Att = { percentage: number | null; days: number; absences: string[]; records: { date: string; period: number; status: string }[] };
type Bal = { assessed_minor: number; paid_minor: number; due_minor: number; overdue_minor: number; advance_minor?: number; currency: string };
type Inv = { id: string; number?: string; invoice_no?: string; total_minor: number; paid_minor: number; due_minor: number; due_date: string | null; status: string };
type Res = { session_id: string; session: string; pct: number | null; sgpa: number | null; rank: number | null; passed: boolean; subjects: Record<string, { grade?: string; total?: number; max?: number; status?: string }> };
type Pickup = { id: string; full_name: string; relation: string; active: boolean };

const ACTIONS: Record<string, string[]> = {
  active: ["campus_transfer", "withdraw", "defer", "transfer_out", "graduate"],
  deferred: ["withdraw", "readmit"],
  withdrawn: ["readmit"],
  transferred: ["readmit"],
  graduated: ["alumni"],
};

function Detail({ id }: { id: string }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const gateOn = caps?.features["campus.gate"]?.state === "enabled";
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const canAtt = on("academics.attendance") && can("academics.attendance.read");
  const canFees = on("finance.fees") && can("finance.invoice.read");
  const canRes = on("academics.exams") && can("exams.result.read");
  const s = useApi<Student>(`/students/${id}`);
  const att = useApi<Att>(canAtt ? `/academics/attendance/students/${id}` : null);
  const bal = useApi<Bal>(canFees ? `/finance/students/${id}/balance` : null);
  const res = useApi<Res[]>(canRes ? `/exams/students/${id}/results` : null);
  const gl = useApi<Guardian[]>(can("students.guardian.read") ? `/students/${id}/guardians` : null);
  const sp = useSearchParams();
  const [tab, setTab] = useState(sp.get("tab") || "profile");
  if (s.loading && !s.data) return <LoadingState />;
  if (s.error) return <ApiErrorView error={s.error} onRetry={s.reload} />;
  const st = s.data!;
  const tabs = [
    { id: "profile", label: "Profile" },
    ...(can("students.guardian.read") ? [{ id: "guardians", label: "Guardians" }] : []),
    ...(canAtt ? [{ id: "attendance", label: "Attendance" }] : []),
    ...(canRes ? [{ id: "results", label: "Results" }] : []),
    ...(canFees ? [{ id: "fees", label: "Fees" }] : []),
    { id: "timeline", label: "Timeline" },
    ...(gateOn && can("campus.gate.read") ? [{ id: "pickups", label: "Authorised pickups" }] : []),
    ...(on("student.portfolio") && can("students.portfolio.read") ? [{ id: "portfolio", label: "Achievements" }] : []),
  ];
  return (
    <>
      <PageHead title={st.full_name} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/students", label: "Students" }, { label: st.admission_no }]}
        actions={can("students.student.transfer") ? <Lifecycle st={st} onDone={s.reload} /> : undefined}>
        <p className="muted">Admission no. {st.admission_no} · <StatusBadge status={st.status} /></p>
      </PageHead>
      <div className="s360-kpis" aria-label="Student at a glance">
        {canAtt && <Kpi label="Attendance" value={att.data?.percentage != null ? `${att.data.percentage}%` : "—"} note={att.data ? `${att.data.days} days, ${att.data.absences.length} absent` : undefined} warn={(att.data?.percentage ?? 100) < 75} onClick={() => setTab("attendance")} />}
        {canRes && <Kpi label="Latest result" value={res.data?.length ? `${res.data[res.data.length - 1].pct ?? "—"}%` : "—"} note={res.data?.length ? res.data[res.data.length - 1].session : "No published results"} onClick={() => setTab("results")} />}
        {canFees && <Kpi label="Fees due" value={bal.data ? formatMinor(bal.data.due_minor, bal.data.currency) : "—"} note={bal.data?.overdue_minor ? `${formatMinor(bal.data.overdue_minor, bal.data.currency)} overdue` : "Nothing overdue"} warn={!!bal.data?.overdue_minor} onClick={() => setTab("fees")} />}
        {gl.data && <Kpi label="Parent portal" value={`${gl.data.filter((g) => g.account === "active").length}/${gl.data.length}`} note={gl.data.some((g) => g.account !== "active") ? "Some guardians not activated" : "All guardians active"} warn={gl.data.some((g) => g.account !== "active")} onClick={() => setTab("guardians")} />}
        <Kpi label="Class" value={st.enrollments?.find((e) => e.status === "active")?.section ?? "—"} note={humanize(st.status)} onClick={() => setTab("profile")} />
      </div>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Student record sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "profile" && <Profile st={st} canEdit={can("students.student.update")} onSaved={s.reload} />}
        {tab === "timeline" && <Timeline id={id} />}
        {tab === "guardians" && <Guardians id={id} canAdd={can("students.guardian.create")} onChange={gl.reload} />}
        {tab === "attendance" && <AttendanceTab a={att} />}
        {tab === "results" && <ResultsTab r={res} />}
        {tab === "fees" && <FeesTab id={id} bal={bal.data} onChanged={bal.reload} />}
        {tab === "pickups" && <Pickups id={id} canEdit={can("students.guardian.update")} />}
        {tab === "portfolio" && <PortfolioTab id={id} canAdd={can("students.portfolio.create")} canVerify={can("students.portfolio.verify")} />}
      </div>
    </>
  );
}

function Kpi({ label, value, note, warn, onClick }: { label: string; value: string; note?: string; warn?: boolean; onClick: () => void }) {
  return (
    <button type="button" className={`s360-kpi${warn ? " warn" : ""}`} onClick={onClick} style={{ textAlign: "left", cursor: "pointer", font: "inherit" }}>
      <div className="l">{label}</div><div className="v">{value}</div>{note && <div className="small muted">{note}</div>}
    </button>
  );
}

function AttendanceTab({ a }: { a: { data: Att | null; loading: boolean; error: unknown; reload: () => void } }) {
  if (a.loading) return <LoadingState />;
  if (a.error) return <ApiErrorView error={a.error} onRetry={a.reload} />;
  if (!a.data?.records.length) return <EmptyState title="No attendance recorded yet" />;
  return (
    <div className="stack">
      <p><strong>{a.data.percentage ?? "—"}%</strong> present over {a.data.days} school days. Absent on: {a.data.absences.length ? a.data.absences.map((d) => formatDate(`${d}T00:00:00`)).join(", ") : "none"}.</p>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Attendance records</caption>
        <thead><tr><th scope="col">Date</th><th scope="col">Period</th><th scope="col">Status</th></tr></thead>
        <tbody>{a.data.records.slice(0, 60).map((r, i) => <tr key={i}><td>{formatDate(`${r.date}T00:00:00`)}</td><td>{r.period === 0 ? "Daily" : r.period}</td><td><StatusBadge status={r.status} /></td></tr>)}</tbody>
      </table></div>
    </div>
  );
}

function ResultsTab({ r }: { r: { data: Res[] | null; loading: boolean; error: unknown; reload: () => void } }) {
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  if (!r.data?.length) return <EmptyState title="No published results yet" />;
  return (
    <div className="stack">
      {r.data.map((x) => (
        <section key={x.session_id} aria-label={x.session}>
          <h3 className="h4">{x.session} · {x.pct ?? "—"}%{x.sgpa != null ? ` · SGPA ${x.sgpa}` : ""}{x.rank ? ` · Rank ${x.rank}` : ""} · <StatusBadge status={x.passed ? "passed" : "failed"} /></h3>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">{x.session} subjects</caption>
            <thead><tr><th scope="col">Subject</th><th scope="col">Marks</th><th scope="col">Grade</th></tr></thead>
            <tbody>{Object.entries(x.subjects).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v.total ?? "—"}{v.max ? ` / ${v.max}` : ""}</td><td>{v.grade ?? "—"}</td></tr>)}</tbody>
          </table></div>
        </section>
      ))}
    </div>
  );
}

function FeesTab({ id, bal, onChanged }: { id: string; bal: Bal | null; onChanged: () => void }) {
  const inv = useApi<{ items: Inv[] }>(`/finance/invoices?student_id=${id}`);
  const { caps } = useSession();
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const canApply = !!caps?.permissions.includes("finance.invoice.approve") && !!bal?.advance_minor && bal.due_minor > 0;
  async function applyAdvance() {
    setErr(null);
    try {
      const r = await api<{ applied_minor: number }>(`/finance/students/${id}/apply-advance`, { body: {} });
      setMsg(`${formatMinor(r.applied_minor)} of advance used on open fees.`); onChanged(); inv.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {bal && <p>Assessed {formatMinor(bal.assessed_minor, bal.currency)} · Paid {formatMinor(bal.paid_minor, bal.currency)} · <strong>Due {formatMinor(bal.due_minor, bal.currency)}</strong>{bal.overdue_minor ? ` · ${formatMinor(bal.overdue_minor, bal.currency)} overdue` : ""}{bal.advance_minor ? ` · Advance held ${formatMinor(bal.advance_minor, bal.currency)}` : ""}</p>}
      {canApply ? <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" onClick={applyAdvance}>Use advance on open fees</button></div> : null}
      {msg ? <p role="status">{msg}</p> : null}
      {err ? <ApiErrorView error={err} /> : null}
      {inv.loading ? <LoadingState /> : inv.error ? <ApiErrorView error={inv.error} onRetry={inv.reload} /> : !inv.data?.items.length ? <EmptyState title="No invoices" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Invoices</caption>
          <thead><tr><th scope="col">Invoice</th><th scope="col">Total</th><th scope="col">Paid</th><th scope="col">Due</th><th scope="col">Due date</th><th scope="col">Status</th></tr></thead>
          <tbody>{inv.data.items.map((x) => <tr key={x.id}><td>{x.number ?? x.invoice_no ?? x.id.slice(0, 8)}</td><td>{formatMinor(x.total_minor)}</td><td>{formatMinor(x.paid_minor)}</td><td>{formatMinor(x.due_minor)}</td><td>{x.due_date ? formatDate(`${x.due_date}T00:00:00`) : "—"}</td><td><StatusBadge status={x.status} /></td></tr>)}</tbody>
        </table></div>
      )}
      <LegacyHistory id={id} />
      <p className="small"><Link href={`/app/cashier?student=${id}`}>Collect a payment at the cashier counter</Link></p>
    </div>
  );
}

function Profile({ st, canEdit, onSaved }: { st: Student; canEdit: boolean; onSaved: () => void }) {
  const [edit, setEdit] = useState(false);
  const [f, setF] = useState({ first_name: st.first_name, last_name: st.last_name, house: st.house ?? "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      await api(`/students/${st.id}`, { method: "PATCH", body: { version: st.version, ...f } });
      setEdit(false);
      onSaved();
    } catch (x) { setErr(x); }
  }
  if (edit)
    return (
      <form onSubmit={save}>
        {err ? (((err as { code?: string }).code === "stale_version")
          ? <div className="error-summary" role="alert">Someone else changed this record. Reload to see the latest version before editing again.</div>
          : <ApiErrorView error={err} />) : null}
        <div className="form-grid">
          <Field id="first_name" label="First name" required>{(a) => <input {...a} className="input" value={f.first_name} onChange={(e) => setF({ ...f, first_name: e.target.value })} />}</Field>
          <Field id="last_name" label="Last name">{(a) => <input {...a} className="input" value={f.last_name} onChange={(e) => setF({ ...f, last_name: e.target.value })} />}</Field>
          <Field id="house" label="House">{(a) => <input {...a} className="input" value={f.house} onChange={(e) => setF({ ...f, house: e.target.value })} maxLength={40} />}</Field>
        </div>
        <div className="btn-row"><button className="btn btn-primary" type="submit">Save changes</button><button className="btn btn-ghost" type="button" onClick={() => setEdit(false)}>Cancel</button></div>
      </form>
    );
  return (
    <>
      <dl className="dl">
        <dt>Full name</dt><dd>{st.full_name}</dd>
        <dt>Date of birth</dt><dd>{st.date_of_birth ? formatDate(st.date_of_birth) : "—"}</dd>
        <dt>Gender</dt><dd>{st.gender ? humanize(st.gender) : "—"}</dd>
        <dt>House</dt><dd>{st.house ?? "—"}</dd>
        <dt>Blood group</dt><dd>{st.blood_group ?? "Restricted or not recorded"}</dd>
        <dt>Address</dt><dd>{st.address ?? "Restricted or not recorded"}</dd>
        <dt>Adult student</dt><dd>{st.is_adult ? `Yes · guardian visibility: ${st.guardian_visibility ?? "full"}` : "No"}</dd>
        <dt>Record version</dt><dd>{st.version}</dd>
      </dl>
      <h3 className="h3" style={{ marginTop: 20 }}>Enrolments</h3>
      {st.enrollments?.length ? (
        <table className="table"><caption className="sr-only">Enrolments</caption>
          <thead><tr><th scope="col">Section</th><th scope="col">Semester</th><th scope="col">Roll no.</th><th scope="col">Status</th></tr></thead>
          <tbody>{st.enrollments.map((e) => <tr key={e.id}><td>{e.section}</td><td>{e.semester ?? "—"}</td><td>{e.roll_no ?? "—"}</td><td><StatusBadge status={e.status} /></td></tr>)}</tbody>
        </table>
      ) : <p className="muted">Not enrolled in a section.</p>}
      {canEdit && <div className="btn-row" style={{ marginTop: 16 }}><button className="btn btn-secondary" onClick={() => setEdit(true)}>Edit profile</button></div>}
    </>
  );
}

function Timeline({ id }: { id: string }) {
  const t = useApi<Ev[]>(`/students/${id}/timeline`);
  if (t.loading) return <LoadingState />;
  if (t.error) return <ApiErrorView error={t.error} onRetry={t.reload} />;
  if (!t.data?.length) return <EmptyState title="No events yet" />;
  return <ApprovalTimeline items={t.data.map((e) => ({ at: e.at, action: humanize(e.kind), reason: e.reason, outcome: e.detail && "to" in e.detail ? `Status → ${String(e.detail.to)}` : undefined }))} />;
}

function Guardians({ id, canAdd, onChange }: { id: string; canAdd: boolean; onChange?: () => void }) {
  const g = useApi<Guardian[]>(`/students/${id}/guardians`);
  const [invite, setInvite] = useState<{ name: string; email: string; expires_at: string; activation_url?: string } | null>(null);
  const [invErr, setInvErr] = useState<unknown>(null);
  async function sendInvite(x: Guardian) {
    setInvErr(null); setInvite(null);
    try {
      const r = await api<{ email: string; expires_at: string; activation_url?: string }>(`/students/${id}/guardians/${x.id}/invite`, { body: {} });
      setInvite({ name: x.full_name, ...r }); g.reload(); onChange?.();
    } catch (e) { setInvErr(e); }
  }
  const [f, setF] = useState({ full_name: "", relationship: "mother", phone: "", email: "", is_primary: false });
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault();
    const v: Record<string, string> = {};
    if (f.full_name.trim().length < 2) v.g_full_name = "Enter the guardian's name";
    if (f.phone && !/^\+?[0-9 ]{7,20}$/.test(f.phone)) v.g_phone = "Phone: digits and spaces, 7–20 characters";
    setErrs(v);
    if (Object.keys(v).length) return;
    setErr(null);
    try {
      const r = await api<{ note: string }>(`/students/${id}/guardians`, { body: { full_name: f.full_name, relationship: f.relationship, phone: f.phone || null, email: f.email || null, is_primary: f.is_primary } });
      setMsg(r.note);
      setF({ full_name: "", relationship: "mother", phone: "", email: "", is_primary: false });
      g.reload();
    } catch (x) {
      const fe = fieldErrors(x);
      if (Object.keys(fe).length) setErrs(Object.fromEntries(Object.entries(fe).map(([k, val]) => [`g_${k}`, val])));
      else setErr(x);
    }
  }
  return (
    <div className="stack">
      {invErr ? <ApiErrorView error={invErr} /> : null}
      {invite && (
        <div role="status" className="card next-step">
          <p><strong>Activation link sent to {invite.name}</strong> ({invite.email}). It works once and expires {formatDate(invite.expires_at)}.
            When they set a password their link to this student becomes verified and they can sign in to the parent portal.</p>
          {invite.activation_url && <p className="small">Sandbox (no email provider yet): give the parent this link — <a href={invite.activation_url}>{invite.activation_url}</a></p>}
        </div>
      )}
      {g.loading ? <LoadingState /> : g.error ? <ApiErrorView error={g.error} onRetry={g.reload} /> : !g.data?.length ? <EmptyState title="No guardians linked" /> : (
        <table className="table"><caption className="sr-only">Guardians</caption>
          <thead><tr><th scope="col">Name</th><th scope="col">Relationship</th><th scope="col">Phone (masked)</th><th scope="col">Primary</th><th scope="col">Can pay</th><th scope="col">Verified</th><th scope="col">Parent portal</th></tr></thead>
          <tbody>{g.data.map((x) => <tr key={x.id}><td>{x.full_name}</td><td>{humanize(x.relationship)}</td><td>{x.phone ?? "—"}</td><td>{x.is_primary ? "Yes" : "No"}</td><td>{x.can_pay ? "Yes" : "No"}</td><td><StatusBadge status={x.verified ? "verified" : "unverified"} /></td>
            <td>{x.account === "active" ? <StatusBadge status="active" /> : canAdd ? (
              <button type="button" className="btn btn-primary btn-sm" disabled={!x.has_email} title={x.has_email ? undefined : "Add an email for this guardian first"} onClick={() => sendInvite(x)}>
                {x.account === "invited" ? "Resend activation link" : "Send activation link"}</button>) : <StatusBadge status={x.account ?? "none"} />}</td></tr>)}</tbody>
        </table>
      )}
      {canAdd && (
        <form onSubmit={add} noValidate aria-labelledby="add-g">
          <h3 id="add-g" className="h3">Link a guardian</h3>
          <ErrorSummary errors={errs} />
          {err ? <ApiErrorView error={err} /> : null}
          {msg && <p role="status" className="badge badge-info">{msg}</p>}
          <div className="form-grid">
            <Field id="g_full_name" label="Full name" required error={errs.g_full_name}>{(a) => <input {...a} className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />}</Field>
            <Field id="g_relationship" label="Relationship" required>{(a) => (
              <select {...a} className="select" value={f.relationship} onChange={(e) => setF({ ...f, relationship: e.target.value })}>
                {["mother", "father", "guardian", "grandparent", "sibling", "other"].map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
              </select>)}</Field>
            <Field id="g_phone" label="Phone" error={errs.g_phone}>{(a) => <input {...a} className="input" inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />}</Field>
            <Field id="g_email" label="Email" error={errs.g_email}>{(a) => <input {...a} className="input" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
          </div>
          <label className="check"><input type="checkbox" checked={f.is_primary} onChange={(e) => setF({ ...f, is_primary: e.target.checked })} /> Primary guardian</label>
          <div className="btn-row" style={{ marginTop: 12 }}><button className="btn btn-primary" type="submit">Link guardian</button></div>
        </form>
      )}
    </div>
  );
}

function Pickups({ id, canEdit }: { id: string; canEdit: boolean }) {
  const p = useApi<Pickup[]>(`/students/${id}/pickups`);
  const [f, setF] = useState({ full_name: "", relation: "", phone_last4: "" });
  const [revoking, setRevoking] = useState<Pickup | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      await api(`/students/${id}/pickups`, { body: { full_name: f.full_name, relation: f.relation, phone_last4: f.phone_last4 || null } });
      setF({ full_name: "", relation: "", phone_last4: "" });
      p.reload();
    } catch (x) { setErr(x); }
  }
  async function revoke() {
    if (!revoking) return;
    try {
      await api(`/students/${id}/pickups/${revoking.id}/revoke`, { body: { reason } });
      setRevoking(null); setReason(""); p.reload();
    } catch (x) { setErr(x); setRevoking(null); }
  }
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      {p.loading ? <LoadingState /> : p.error ? <ApiErrorView error={p.error} onRetry={p.reload} /> : !p.data?.length ? <EmptyState title="No authorised pickups" /> : (
        <table className="table"><caption className="sr-only">Authorised pickups</caption>
          <thead><tr><th scope="col">Name</th><th scope="col">Relation</th><th scope="col">Status</th>{canEdit && <th scope="col">Action</th>}</tr></thead>
          <tbody>{p.data.map((x) => <tr key={x.id}><td>{x.full_name}</td><td>{x.relation}</td><td><StatusBadge status={x.active ? "active" : "revoked"} /></td>
            {canEdit && <td>{x.active && <button className="btn btn-danger btn-sm" onClick={() => setRevoking(x)}>Revoke</button>}</td>}</tr>)}</tbody>
        </table>
      )}
      {canEdit && (
        <form onSubmit={add} aria-labelledby="add-p">
          <h3 id="add-p" className="h3">Add authorised pickup</h3>
          <div className="form-grid">
            <Field id="p_name" label="Full name" required>{(a) => <input {...a} className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} minLength={2} />}</Field>
            <Field id="p_rel" label="Relation" required>{(a) => <input {...a} className="input" value={f.relation} onChange={(e) => setF({ ...f, relation: e.target.value })} maxLength={40} />}</Field>
            <Field id="p_last4" label="Phone last 4 digits" hint="Used by the gate to confirm identity">{(a) => <input {...a} className="input" inputMode="numeric" pattern="\d{4}" maxLength={4} value={f.phone_last4} onChange={(e) => setF({ ...f, phone_last4: e.target.value })} />}</Field>
          </div>
          <button className="btn btn-primary" type="submit">Add pickup</button>
        </form>
      )}
      <ConfirmDialog open={!!revoking} title={`Revoke pickup for ${revoking?.full_name ?? ""}?`} destructive confirmLabel="Revoke authorisation"
        body="The gate will refuse this person from now on. A reason is recorded in the audit history." onCancel={() => setRevoking(null)} onConfirm={revoke}>
        <Field id="revoke_reason" label="Reason" required hint="At least 5 characters">{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </div>
  );
}

type Clear = { clear: boolean; can_override: boolean; items: { dept: string; label: string; status: string; detail: string }[] };
const NEEDS_CLEARANCE = ["graduate", "transfer_out", "withdraw"];

function Lifecycle({ st, onDone }: { st: Student; onDone: () => void }) {
  const actions = ACTIONS[st.status] ?? [];
  const [action, setAction] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState(false);
  const [tc, setTc] = useState(true);
  const [sectionId, setSectionId] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const cl = useApi<Clear>(action && NEEDS_CLEARANCE.includes(action) ? `/students/${st.id}/clearance?action=${action}` : null);
  const pickSection = action === "readmit" || action === "campus_transfer";
  const secsAll = useApi<{ id: string; name: string; campus_id?: string }[]>(pickSection ? "/academics/sections" : null);
  const secs = { data: action === "campus_transfer" ? secsAll.data?.filter((x) => x.campus_id !== st.campus_id) : secsAll.data };
  if (!actions.length) return msg ? <p role="status">{msg}</p> : null;
  const pending = cl.data?.items.filter((i) => i.status === "pending") ?? [];
  async function go() {
    setErr(null);
    try {
      if (action === "campus_transfer") {
        await api(`/students/${st.id}/campus-transfer`, { body: { to_section_id: sectionId, reason } });
        setMsg("Transfer requested. It happens when someone who manages the new campus approves it on the Students page.");
        setAction(null); setReason(""); setSectionId(""); onDone(); return;
      }
      const r = await api<{ status: string; tc_requested?: boolean; clearance_overridden?: string[] }>(`/students/${st.id}/lifecycle`, { body: { action, reason, override_clearance: override, issue_tc: tc, section_id: sectionId || null } });
      setMsg(`Status is now ${humanize(r.status)}.${r.tc_requested ? " A Transfer Certificate was requested; approve it in Document Studio." : ""}${r.clearance_overridden?.length ? ` Clearance overridden: ${r.clearance_overridden.join(", ")}.` : ""}`);
      setAction(null); setReason(""); setOverride(false); onDone();
    } catch (x) { setErr(x); }
  }
  const blocked = !!action && NEEDS_CLEARANCE.includes(action) && (cl.loading || (pending.length > 0 && !override));
  return (
    <>
      <label htmlFor="lc" className="sr-only">Change status</label>
      <select id="lc" className="select" value="" onChange={(e) => { if (e.target.value) { setAction(e.target.value); setErr(null); setOverride(false); } }} style={{ width: "auto" }}>
        <option value="">Change status…</option>
        {actions.map((a) => <option key={a} value={a}>{humanize(a)}</option>)}
      </select>
      {msg && <p role="status">{msg}</p>}
      <ConfirmDialog open={!!action} title={`${humanize(action ?? "")} ${st.full_name}?`} destructive={action !== "readmit"} confirmLabel={blocked ? "Clearance pending" : humanize(action ?? "Confirm")}
        body="This changes the student's status and enrolments. It is recorded on the timeline and in the audit history." onCancel={() => setAction(null)} onConfirm={() => { if (!blocked) go(); }}>
        {action && NEEDS_CLEARANCE.includes(action) && (
          <div className="stack">
            <strong>Department clearance (no dues)</strong>
            {cl.loading ? <LoadingState /> : cl.error ? <ApiErrorView error={cl.error} /> : (
              <ul className="clearance">
                {cl.data?.items.map((i) => <li key={i.dept} className={i.status}><StatusBadge status={i.status} /> <strong>{i.label}</strong> <span className="meta">{i.detail}</span></li>)}
              </ul>
            )}
            {pending.length > 0 && (cl.data?.can_override
              ? <label className="check"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> Override pending clearance (reason is recorded)</label>
              : <p className="error-text">Clear the pending departments first, or ask the principal to override.</p>)}
            {action !== "graduate" && <label className="check"><input type="checkbox" checked={tc} onChange={(e) => setTc(e.target.checked)} /> Request a Transfer Certificate</label>}
          </div>
        )}
        {pickSection && (
          <Field id="lc_sec" label={action === "campus_transfer" ? "Class on the new campus" : "Rejoin class"} required>{(a) => <select {...a} className="select" value={sectionId} onChange={(e) => setSectionId(e.target.value)}><option value="">Choose…</option>{secs.data?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>}</Field>
        )}
        <Field id="lc_reason" label="Reason" required hint="At least 5 characters">{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="students"><Detail id={id} /></ModuleGate>;
}

type Legacy = { note: string; items: { legacy_receipt_no: string; paid_on: string; kind: string; amount_minor: number; mode: string | null }[] };

/** Receipts and refunds from the previous system, shown only when the student was migrated with them. */
function LegacyHistory({ id }: { id: string }) {
  const r = useApi<Legacy>(`/students/${id}/legacy-fee-history`);
  if (!r.data?.items.length) return null;
  return (
    <details className="card">
      <summary>Earlier receipts from the previous system ({r.data.items.length})</summary>
      <p className="meta">{r.data.note}</p>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Earlier receipts</caption>
        <thead><tr><th scope="col">Old receipt no.</th><th scope="col">Date</th><th scope="col">Type</th><th scope="col">Amount</th><th scope="col">Mode</th></tr></thead>
        <tbody>{r.data.items.map((h) => <tr key={h.legacy_receipt_no}><td>{h.legacy_receipt_no}</td><td>{formatDate(`${h.paid_on}T00:00:00`)}</td><td>{h.kind === "refund" ? "Refund" : "Payment"}</td><td>{formatMinor(h.amount_minor)}</td><td>{h.mode ?? "—"}</td></tr>)}</tbody>
      </table></div>
    </details>
  );
}

type Achievement = { id: string; title: string; category: string; level: string; awarded_on: string; description: string | null; house_points: number; status: string; has_evidence: boolean; recorded_by_me: boolean; decision_note: string | null };

/** Achievements: recorded by staff, verified by someone else, then visible to the family. */
function PortfolioTab({ id, canAdd, canVerify }: { id: string; canAdd: boolean; canVerify: boolean }) {
  const r = useApi<{ items: Achievement[]; summary: { verified: number; house_points: number } }>(`/students/${id}/portfolio`);
  const [f, setF] = useState({ title: "", category: "academic", level: "school", awarded_on: "", house_points: "" });
  const [file, setFile] = useState<File | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      let evidence: string | null = null;
      if (file) { const fd = new FormData(); fd.append("file", file); evidence = (await apiUpload<{ file_id: string }>("/portfolio/uploads", fd)).file_id; }
      await api(`/students/${id}/achievements`, { body: { ...f, house_points: Number(f.house_points || 0), evidence_file_id: evidence } });
      setF({ title: "", category: "academic", level: "school", awarded_on: "", house_points: "" }); setFile(null); r.reload();
    } catch (x) { setErr(x); }
  }
  async function decide(a: Achievement, decision: "verify" | "reject") {
    setErr(null);
    try { await api(`/portfolio/achievements/${a.id}/decision`, { body: { decision } }); r.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      {r.loading ? <LoadingState /> : r.error ? <ApiErrorView error={r.error} /> : !r.data?.items.length ? <EmptyState title="No achievements recorded" /> : (
        <>
          <p className="meta">{r.data.summary.verified} verified · {r.data.summary.house_points} house points</p>
          <ul className="item-list">{r.data.items.map((a) => (
            <li key={a.id}><div style={{ flex: 1 }}><strong>{a.title}</strong> <span className="meta">{a.category} · {a.level.replace("_", " ")} · {formatDate(`${a.awarded_on}T00:00:00`)}{a.house_points ? ` · ${a.house_points} house points` : ""}{a.has_evidence ? " · certificate attached" : ""}</span></div>
              <StatusBadge status={a.status} />
              {canVerify && a.status === "submitted" && (a.recorded_by_me ? <span className="meta">Someone else verifies this.</span> : <>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(a, "verify")}>Verify</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(a, "reject")}>Reject</button></>)}
            </li>))}
          </ul>
        </>
      )}
      {canAdd && (
        <form className="filter-bar" onSubmit={add} aria-label="Record an achievement">
          <input className="input" style={{ maxWidth: 240 }} required minLength={3} aria-label="Achievement" placeholder="Achievement" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
          <select className="select" aria-label="Category" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{["academic", "sports", "arts", "service", "leadership", "other"].map((c) => <option key={c} value={c}>{c}</option>)}</select>
          <select className="select" aria-label="Level" value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}>{["class", "school", "inter_school", "district", "state", "national", "international"].map((c) => <option key={c} value={c}>{c.replace("_", " ")}</option>)}</select>
          <input className="input" required type="date" aria-label="Date" value={f.awarded_on} onChange={(e) => setF({ ...f, awarded_on: e.target.value })} />
          <input className="input" style={{ maxWidth: 110 }} type="number" min={0} max={100} aria-label="House points" placeholder="House points" value={f.house_points} onChange={(e) => setF({ ...f, house_points: e.target.value })} />
          <input type="file" accept="application/pdf,image/png,image/jpeg" aria-label="Certificate" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <button type="submit" className="btn btn-ghost btn-sm">Record</button>
        </form>
      )}
    </div>
  );
}
