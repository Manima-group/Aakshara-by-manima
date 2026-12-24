"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Issue = { id: string; doc_type: string; number: string | null; status: string; subject_type: string; subject_id: string; subject_name: string | null; admission_no: string | null; reason: string | null; created_at: string; requested_by_me: boolean };

function Certificates() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [status, setStatus] = useState("pending");
  const list = useApi<Issue[]>(`/documents/issues${status ? `?status=${status}` : ""}`);
  const [revoke, setRevoke] = useState<Issue | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function approve(i: Issue) {
    setErr(null);
    try { const r = await api<Issue>(`/documents/issues/${i.id}/approve`, { body: {} }); setMsg(`${humanize(i.doc_type)} ${r.number ?? ""} issued.`); list.reload(); } catch (x) { setErr(x); }
  }
  async function pdf(i: Issue) {
    setErr(null);
    try { const r = await api<{ url: string }>(`/documents/issues/${i.id}/pdf`); window.open(r.url, "_blank", "noopener"); } catch (x) { setErr(x); }
  }
  async function doRevoke() {
    const i = revoke!; setRevoke(null); setErr(null);
    try { await api(`/documents/issues/${i.id}/revoke`, { body: { reason } }); setMsg("Revoked."); setReason(""); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Certificates" crumbs={[{ href: "/app", label: "Home" }, { label: "Certificates" }]}>
        <p className="muted">Transfer certificates, bonafide and other governed documents. A request is approved by someone other than the person who raised it; the issued PDF gets a number and a verification checksum.</p>
      </PageHead>
      {(can("documents.issue.create") || (caps?.features["documents.bulk"]?.state === "enabled" && can("documents.job.create"))) && (
        <div className="grid-2">
          {can("documents.issue.create") && <RequestCertificate onDone={() => { setStatus("pending"); list.reload(); }} />}
          {caps?.features["documents.bulk"]?.state === "enabled" && can("documents.job.create") && can("academics.structure.read") && <ClassIdCards onDone={() => list.reload()} />}
        </div>
      )}
      <section className="card stack">
        <div className="filter-bar">
          <label htmlFor="ce-status">Status</label>
          <select id="ce-status" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
            {["pending", "issued", "revoked", ""].map((s) => <option key={s} value={s}>{s ? humanize(s) : "All"}</option>)}
          </select>
        </div>
        {msg && <p role="status">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing here">Requests appear when a student leaves (TC) or staff request a certificate.</EmptyState> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Certificates</caption>
            <thead><tr><th scope="col">Document</th><th scope="col">For</th><th scope="col">Requested</th><th scope="col">Number</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
            <tbody>{list.data.map((i) => (
              <tr key={i.id}>
                <td>{humanize(i.doc_type)}</td>
                <td>{i.subject_type === "student" ? <Link href={`/app/students/${i.subject_id}`}>{i.subject_name ?? "Student"}</Link> : humanize(i.subject_type)} <span className="meta">{i.admission_no}</span></td>
                <td>{formatDateTime(i.created_at)}</td><td>{i.number ?? "—"}</td><td><StatusBadge status={i.status} /></td>
                <td><div className="btn-row">
                  {i.status === "pending" && can("documents.issue.approve") && (i.requested_by_me ? <span className="meta">You requested this; someone else approves</span> : <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(i)}>Approve &amp; issue</button>)}
                  {i.status === "issued" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => pdf(i)}>Open PDF</button>}
                  {i.status === "issued" && can("documents.issue.revoke") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRevoke(i)}>Revoke</button>}
                </div></td>
              </tr>))}
            </tbody></table></div>
        )}
      </section>
      <ConfirmDialog open={!!revoke} title="Revoke certificate?" destructive confirmLabel="Revoke" onCancel={() => setRevoke(null)} onConfirm={doRevoke}
        body={<p>The verification page will show it as revoked. The PDF number is never reused.</p>}>
        <Field id="rv-reason" label="Reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

const REQUESTABLE = [
  { v: "bonafide", l: "Bonafide certificate" }, { v: "character_certificate", l: "Character certificate" },
  { v: "id_card", l: "Identity card" }, { v: "transfer_certificate", l: "Transfer certificate (only after exit clearance)" },
];

function RequestCertificate({ onDone }: { onDone: () => void }) {
  const [sid, setSid] = useState<string | null>(null);
  const [f, setF] = useState({ doc_type: "bonafide", purpose: "", period: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const types = REQUESTABLE.filter((t) => t.v !== "transfer_certificate");
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const data: Record<string, string> = {};
      if (f.purpose.trim()) data.purpose = f.purpose.trim();
      if (f.period.trim()) data.period = f.period.trim();
      const r = await api<{ status: string; number: string | null }>("/documents/issues", { body: { doc_type: f.doc_type, subject_type: "student", subject_id: sid, data } });
      setMsg(r.status === "issued" ? `Issued ${r.number ?? ""}.` : "Request raised. Someone else approves it before the certificate is issued.");
      setF({ ...f, purpose: "", period: "" }); onDone();
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" aria-labelledby="rq-h" onSubmit={submit}>
      <h2 id="rq-h" className="h3">Request a certificate</h2>
      <StudentFinder selected={sid} onPick={setSid} />
      <div className="form-grid">
        <Field id="rq-type" label="Certificate" required>{(a) => <select {...a} className="select" value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>{types.map((t) => <option key={t.v} value={t.v}>{t.l}</option>)}</select>}</Field>
        <Field id="rq-purpose" label="Purpose" hint="Printed on the certificate, for example Passport application">{(a) => <input {...a} className="input" maxLength={300} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} />}</Field>
        {f.doc_type === "character_certificate" && <Field id="rq-period" label="Period of study" hint="For example 2019 to 2026">{(a) => <input {...a} className="input" maxLength={100} value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} />}</Field>}
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="next-step">{msg}</p>}
      <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!sid}>Raise request</button></div>
    </form>
  );
}

type Sec = { id: string; name: string };
type Job = { id: string; status: string; total: number; progress: number };

function ClassIdCards({ onDone }: { onDone: () => void }) {
  const secs = useApi<Sec[]>("/academics/sections");
  const [sec, setSec] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [job, setJob] = useState<Job | null>(null);
  async function run(e: FormEvent) {
    e.preventDefault(); setErr(null); setJob(null);
    try {
      const st = await api<{ items: { id: string }[] }>(`/students?section_id=${sec}&limit=200`);
      if (!st.items.length) { setErr(new Error("This class has no enrolled students.")); return; }
      setJob(await api<Job>("/documents/jobs", { body: { doc_type: "id_card", subject_ids: st.items.map((x) => x.id) } }));
      onDone();
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" aria-labelledby="idc-h" onSubmit={run}>
      <h2 id="idc-h" className="h3">Identity cards for a class</h2>
      <p className="meta">Issues one identity card for every enrolled student in the class (up to 200). Open or print them from the Issued list below.</p>
      <Field id="idc-sec" label="Class" required>{(a) => <select {...a} className="select" value={sec} onChange={(e) => setSec(e.target.value)}><option value="">Choose a class</option>{(secs.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      {job && <p role="status" className="next-step">{job.total} identity card{job.total === 1 ? "" : "s"} queued ({humanize(job.status)}).</p>}
      <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!sec}>Raise identity cards</button></div>
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="certificates"><Certificates /></ModuleGate>;
}
