"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { AuditTable } from "@/components/app/AuditTable";
import { PageHead } from "@/design/components";

function Audit() {
  const [action, setAction] = useState("");
  const [applied, setApplied] = useState("");
  return (
    <>
      <PageHead title="Audit history" crumbs={[{ href: "/app", label: "Home" }, { label: "Settings" }, { label: "Audit history" }]}>
        <p className="muted">Append-only record of sensitive actions in your institution. Newest first, up to 500 entries.</p>
      </PageHead>
      <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); setApplied(action.trim()); }}>
        <label htmlFor="a-action">Action</label>
        <input id="a-action" className="input" style={{ width: 260 }} placeholder="e.g. student.created" value={action} onChange={(e) => setAction(e.target.value)} maxLength={120} />
        <button className="btn btn-secondary btn-sm" type="submit">Filter</button>
      </form>
      <AuditTable endpoint="/institution/audit-events" action={applied} />
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="audit"><Audit /></ModuleGate>;
}
