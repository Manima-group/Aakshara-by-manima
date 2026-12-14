"use client";

import { useState } from "react";
import { PageHead } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { PCRUMB } from "@/components/platform/common";

export default function PlatformAudit() {
  const [action, setAction] = useState("");
  return (
    <>
      <PageHead title="Platform audit" crumbs={[PCRUMB, { label: "Audit" }]}>
        <p className="muted">Append-only record of platform and tenant actions. Filter by an exact action such as <code>entitlement.commit</code>.</p>
      </PageHead>
      <div className="filter-bar" role="search">
        <label htmlFor="aa">Action</label>
        <input id="aa" className="input" value={action} onChange={(e) => setAction(e.target.value)} />
      </div>
      <DataTable endpoint="/platform/audit-events" query={{ action: action || undefined, limit: "200" }} caption="Platform audit events" exportName="platform-audit"
        columns={[{ key: "at", label: "When", kind: "date" }, { key: "actor", label: "Actor" }, { key: "action", label: "Action" }, { key: "target_type", label: "Target" },
          { key: "outcome", label: "Outcome", kind: "status" }, { key: "reason", label: "Reason" }, { key: "request_id", label: "Request" }]} />
    </>
  );
}
