"use client";

import Link from "next/link";
import { useState } from "react";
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

export default function Page() {
  return <ModuleGate slug="certificates"><Certificates /></ModuleGate>;
}
