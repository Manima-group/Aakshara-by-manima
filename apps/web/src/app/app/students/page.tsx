"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ModuleGate } from "@/components/app/ModuleGate";
import { DataTable } from "@/design/DataTable";
import { PageHead, StatusBadge } from "@/design/components";
import { useSession } from "@/lib/session";

type Row = { id: string; admission_no: string; full_name: string; first_name: string; status: string; is_adult: boolean };

const STATUSES = ["", "active", "withdrawn", "deferred", "graduated", "alumni", "transferred"];

function StudentsInner() {
  const sp = useSearchParams();
  const { caps } = useSession();
  const [status, setStatus] = useState("");
  const canCreate = caps?.permissions.includes("students.student.create");
  return (
    <>
      <PageHead title="Students" crumbs={[{ href: "/app", label: "Home" }, { label: "Students" }]}
        actions={canCreate ? <Link className="btn btn-primary" href="/app/students/new">Add student</Link> : undefined} />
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
