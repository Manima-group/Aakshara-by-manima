"use client";

import Link from "next/link";
import { PageHead } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { PCRUMB } from "@/components/platform/common";
import { humanize } from "@/lib/format";

type Case = { id: string; tenant_id: string; subject: string; status: string; priority: string; sla_due_at: string | null };

export default function SupportPage() {
  return (
    <>
      <PageHead title="Support cases" crumbs={[PCRUMB, { label: "Support" }]}>
        <p className="muted">Support staff see case metadata only. Tenant data access requires a time-boxed, audited support grant.</p>
      </PageHead>
      <DataTable<Case & Record<string, unknown>> endpoint="/platform/support/cases" caption="Support cases" exportName="support-cases" rowKey={(r) => r.id} emptyTitle="No open support cases"
        columns={[
          { key: "subject", label: "Subject" }, { key: "priority", label: "Priority", render: (r) => humanize(r.priority) },
          { key: "status", label: "Status", kind: "status" }, { key: "sla_due_at", label: "SLA due", kind: "date" },
          { key: "tenant_id", label: "Institution", render: (r) => <Link href={`/platform/tenants/${r.tenant_id}`}>Open</Link> },
        ]} />
    </>
  );
}
