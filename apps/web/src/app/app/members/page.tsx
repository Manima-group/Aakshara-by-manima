"use client";

import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { DataTable } from "@/design/DataTable";
import { ConfirmDialog, ErrorSummary, Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { fieldErrors } from "@/lib/useApi";

/** Roles an institution may assign (institution_owner is never assignable; mirrors the API allowlist). */
const ASSIGNABLE_ROLES = ["principal", "campus_admin", "hod", "faculty", "exam_controller", "accountant", "cashier", "hr", "payroll",
  "admission_counsellor", "admission_reviewer", "transport_manager", "gate_security", "clinic", "counsellor", "librarian", "hostel_warden", "store_manager",
  "placement_officer", "research_coordinator", "lms_coordinator", "auditor", "migration_admin", "studio_admin", "guardian", "student"];

type Member = { id: string; name: string; email: string; roles: string[]; status: string };

function RolePicker({ value, onChange, idPrefix }: { value: string[]; onChange: (v: string[]) => void; idPrefix: string }) {
  return (
    <fieldset className="field"><legend>Roles</legend>
      <div className="form-grid">
        {ASSIGNABLE_ROLES.map((r) => (
          <label className="check" key={r} htmlFor={`${idPrefix}-${r}`}>
            <input id={`${idPrefix}-${r}`} type="checkbox" checked={value.includes(r)} onChange={(e) => onChange(e.target.checked ? [...value, r] : value.filter((x) => x !== r))} />
            {humanize(r)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Members() {
  const { caps, me } = useSession();
  const canInvite = !!caps?.permissions.includes("tenancy.member.create");
  const canAdmin = !!caps?.permissions.includes("tenancy.member.administer");
  const [reload, setReload] = useState(0);
  const [f, setF] = useState({ full_name: "", email: "", roles: [] as string[] });
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [editing, setEditing] = useState<Member | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [reason, setReason] = useState("");

  async function invite(e: FormEvent) {
    e.preventDefault();
    const v: Record<string, string> = {};
    if (f.full_name.trim().length < 2) v.m_name = "Enter the staff member's name";
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email)) v.m_email = "Enter a valid email address";
    if (!f.roles.length) v["m-roles"] = "Choose at least one role";
    setErrs(v);
    if (Object.keys(v).length) return;
    setErr(null);
    try {
      await api("/institution/members", { body: f });
      setMsg(`Invitation queued for ${f.email}.`);
      setF({ full_name: "", email: "", roles: [] });
      setReload((n) => n + 1);
    } catch (x) {
      const fe = fieldErrors(x);
      if (Object.keys(fe).length) setErrs(fe); else setErr(x);
    }
  }
  async function saveRoles() {
    if (!editing) return;
    try {
      await api(`/institution/members/${editing.id}/roles`, { method: "PUT", body: { roles, reason } });
      setMsg(`Roles updated for ${editing.name}.`);
      setReload((n) => n + 1);
    } catch (x) { setErr(x); }
    setEditing(null); setReason("");
  }
  return (
    <>
      <PageHead title="Staff & roles" crumbs={[{ href: "/app", label: "Home" }, { label: "Settings" }, { label: "Staff & roles" }]} />
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      <DataTable<Member>
        endpoint="/institution/members" caption="Staff members" exportName="members" reloadKey={reload}
        columns={[
          { key: "name", label: "Name" },
          { key: "email", label: "Email" },
          { key: "roles", label: "Roles", render: (r) => r.roles.map(humanize).join(", ") },
          { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
          ...(canAdmin ? [{ key: "_a", label: "Action", render: (r: Member) => r.email === me.user.email ? <span className="muted small">You</span> :
            <button className="btn btn-secondary btn-sm" onClick={() => { setEditing(r); setRoles(r.roles.filter((x) => x !== "institution_owner")); }}>Change roles</button> }] : []),
        ]}
      />
      {canInvite && (
        <form className="card" style={{ marginTop: 24 }} onSubmit={invite} noValidate aria-labelledby="inv">
          <h2 id="inv" className="h3">Invite staff member</h2>
          <ErrorSummary errors={errs} />
          <div className="form-grid">
            <Field id="m_name" label="Full name" required error={errs.m_name}>{(a) => <input {...a} className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />}</Field>
            <Field id="m_email" label="Work email" required error={errs.m_email}>{(a) => <input {...a} className="input" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
          </div>
          <div id="m-roles"><RolePicker idPrefix="inv" value={f.roles} onChange={(roles) => setF({ ...f, roles })} /></div>
          {errs["m-roles"] && <p className="err">{errs["m-roles"]}</p>}
          <button className="btn btn-primary" type="submit">Send invitation</button>
        </form>
      )}
      <ConfirmDialog open={!!editing} title={`Change roles for ${editing?.name ?? ""}`} confirmLabel="Save roles" onCancel={() => setEditing(null)} onConfirm={saveRoles}
        body="Role changes take effect on the member's next request and are recorded in the audit history. You cannot change your own roles.">
        <RolePicker idPrefix="edit" value={roles} onChange={setRoles} />
        <Field id="r_reason" label="Reason" required>{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="members"><Members /></ModuleGate>;
}
