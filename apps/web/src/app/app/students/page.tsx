"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ModuleGate } from "@/components/app/ModuleGate";
import { DataTable } from "@/design/DataTable";
import { PageHead, StatusBadge } from "@/design/components";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Row = { id: string; admission_no: string; full_name: string; first_name: string; status: string; is_adult: boolean };

type Transfer = { id: string; student_id: string; full_name: string; admission_no: string; reason: string; can_decide: boolean };

function PendingTransfers() {
  const list = useApi<Transfer[]>("/students/campus-transfers/pending");
  const [msg, setMsg] = useState("");
  if (!list.data?.length) return msg ? <p role="status">{msg}</p> : null;
  async function decide(t: Transfer, approve: boolean) {
    try { await api(`/students/campus-transfers/${t.id}/decide`, { body: { approve } }); setMsg(approve ? "Transfer approved." : "Transfer rejected."); }
    catch { setMsg("That could not be saved. Refresh and try again."); }
    list.reload();
  }
  return (
    <section className="card stack" aria-labelledby="ct-h">
      <h2 id="ct-h" className="h3">Campus transfers waiting</h2>
      {msg && <p role="status">{msg}</p>}
      <ul className="item-list">{list.data.map((t) => (
        <li key={t.id}><Link href={`/app/students/${t.student_id}`}>{t.full_name}</Link> <span className="meta">{t.admission_no} · {t.reason}</span>
          {t.can_decide ? <span className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => decide(t, true)}>Approve</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(t, false)}>Reject</button></span> : <span className="meta"> · waiting for the other campus</span>}</li>))}
      </ul>
    </section>
  );
}

const STATUSES = ["", "active", "withdrawn", "deferred", "graduated", "alumni", "transferred"];

function StudentsInner() {
  const sp = useSearchParams();
  const { caps } = useSession();
  const [status, setStatus] = useState("");
  const canCreate = caps?.permissions.includes("students.student.create");
  const canTransfer = !!caps?.permissions.includes("students.student.transfer");
  return (
    <>
      <PageHead title="Students" crumbs={[{ href: "/app", label: "Home" }, { label: "Students" }]}
        actions={canCreate ? <Link className="btn btn-primary" href="/app/students/new">Add student</Link> : undefined} />
      {canTransfer && <PendingTransfers />}
      <div className="filter-bar" role="group" aria-label="Filters">
        <label htmlFor="f-status">Status</label>
        <select id="f-status" className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => <option key={s} value={s}>{s ? s[0].toUpperCase() + s.slice(1) : "All statuses"}</option>)}
        </select>
      </div>
      <DataTable<Row>
        endpoint="/students"
        caption="Students"
        searchable
        initialSearch={sp.get("q") ?? ""}
        query={{ status: status || undefined }}
        defaultSort="admission_no"
        exportName="students"
        emptyTitle="No students match"
        columns={[
          { key: "admission_no", label: "Admission no.", sortable: true },
          { key: "full_name", label: "Name", render: (r) => <Link href={`/app/students/${r.id}`}>{r.full_name}</Link> },
          { key: "first_name", label: "First name", sortable: true },
          { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
          { key: "is_adult", label: "Adult", render: (r) => (r.is_adult ? "Yes" : "No") },
        ]}
      />
    </>
  );
}

export default function StudentsPage() {
  return (
    <ModuleGate slug="students">
      <Suspense fallback={null}><StudentsInner /></Suspense>
    </ModuleGate>
  );
}
