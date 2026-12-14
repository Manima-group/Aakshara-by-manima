"use client";

import { use, useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ApprovalTimeline, ConfirmDialog, ErrorSummary, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { fieldErrors, useApi } from "@/lib/useApi";

type Student = {
  id: string; admission_no: string; full_name: string; first_name: string; last_name: string; status: string; is_adult: boolean; version: number;
  date_of_birth?: string | null; gender?: string | null; house?: string | null; blood_group?: string | null; address?: string | null;
  guardian_visibility?: string | null; enrollments?: { id: string; section: string; semester: number | null; roll_no: string | null; status: string }[];
};
type Ev = { kind: string; detail: Record<string, unknown> | null; reason: string | null; at: string };
type Guardian = { id: string; full_name: string; relationship: string; phone: string | null; can_pay: boolean; is_primary: boolean; verified: boolean };
type Pickup = { id: string; full_name: string; relation: string; active: boolean };

const ACTIONS: Record<string, string[]> = {
  active: ["withdraw", "defer", "transfer_out", "graduate"],
  deferred: ["withdraw", "readmit"],
  withdrawn: ["readmit"],
  transferred: ["readmit"],
  graduated: ["alumni"],
};

function Detail({ id }: { id: string }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const gateOn = caps?.features["campus.gate"]?.state === "enabled";
  const s = useApi<Student>(`/students/${id}`);
  const [tab, setTab] = useState("profile");
  if (s.loading && !s.data) return <LoadingState />;
  if (s.error) return <ApiErrorView error={s.error} onRetry={s.reload} />;
  const st = s.data!;
  const tabs = [
    { id: "profile", label: "Profile" },
    { id: "timeline", label: "Timeline" },
    ...(can("students.guardian.read") ? [{ id: "guardians", label: "Guardians" }] : []),
    ...(gateOn && can("campus.gate.read") ? [{ id: "pickups", label: "Authorised pickups" }] : []),
  ];
  return (
    <>
      <PageHead title={st.full_name} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/students", label: "Students" }, { label: st.admission_no }]}
        actions={can("students.student.transfer") ? <Lifecycle st={st} onDone={s.reload} /> : undefined}>
        <p className="muted">Admission no. {st.admission_no} · <StatusBadge status={st.status} /></p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Student record sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "profile" && <Profile st={st} canEdit={can("students.student.update")} onSaved={s.reload} />}
        {tab === "timeline" && <Timeline id={id} />}
        {tab === "guardians" && <Guardians id={id} canAdd={can("students.guardian.create")} />}
        {tab === "pickups" && <Pickups id={id} canEdit={can("students.guardian.update")} />}
      </div>
    </>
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

function Guardians({ id, canAdd }: { id: string; canAdd: boolean }) {
  const g = useApi<Guardian[]>(`/students/${id}/guardians`);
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
      {g.loading ? <LoadingState /> : g.error ? <ApiErrorView error={g.error} onRetry={g.reload} /> : !g.data?.length ? <EmptyState title="No guardians linked" /> : (
        <table className="table"><caption className="sr-only">Guardians</caption>
          <thead><tr><th scope="col">Name</th><th scope="col">Relationship</th><th scope="col">Phone (masked)</th><th scope="col">Primary</th><th scope="col">Can pay</th><th scope="col">Verified</th></tr></thead>
          <tbody>{g.data.map((x) => <tr key={x.id}><td>{x.full_name}</td><td>{humanize(x.relationship)}</td><td>{x.phone ?? "—"}</td><td>{x.is_primary ? "Yes" : "No"}</td><td>{x.can_pay ? "Yes" : "No"}</td><td><StatusBadge status={x.verified ? "verified" : "unverified"} /></td></tr>)}</tbody>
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

function Lifecycle({ st, onDone }: { st: Student; onDone: () => void }) {
  const actions = ACTIONS[st.status] ?? [];
  const [action, setAction] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  if (!actions.length) return null;
  async function go() {
    try {
      await api(`/students/${st.id}/lifecycle`, { body: { action, reason } });
      setAction(null); setReason(""); onDone();
    } catch (x) { setErr(x); setAction(null); }
  }
  return (
    <>
      <label htmlFor="lc" className="sr-only">Change status</label>
      <select id="lc" className="select" value="" onChange={(e) => e.target.value && setAction(e.target.value)} style={{ width: "auto" }}>
        <option value="">Change status…</option>
        {actions.map((a) => <option key={a} value={a}>{humanize(a)}</option>)}
      </select>
      {err ? <ApiErrorView error={err} /> : null}
      <ConfirmDialog open={!!action} title={`${humanize(action ?? "")} ${st.full_name}?`} destructive={action !== "readmit"} confirmLabel={humanize(action ?? "Confirm")}
        body="This changes the student's status and enrolments. It is recorded on the timeline and in the audit history." onCancel={() => setAction(null)} onConfirm={go}>
        <Field id="lc_reason" label="Reason" required hint="At least 5 characters">{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="students"><Detail id={id} /></ModuleGate>;
}
