"use client";

import { DataTable } from "@/design/DataTable";
import { StatusBadge } from "@/design/components";
import { formatDateTime } from "@/lib/format";

type Row = { id: string; actor: string | null; action: string; target_type: string | null; target_id: string | null; outcome: string; reason: string | null; request_id: string | null; at: string; tenant_id?: string | null };

export function AuditTable({ endpoint, action, tenantId }: { endpoint: string; action?: string; tenantId?: string }) {
  return (
    <DataTable<Row>
      endpoint={endpoint}
      query={{ action: action || undefined, tenant_id: tenantId, limit: "500" }}
      caption="Audit events"
      exportName="audit"
      emptyTitle="No audit events"
      columns={[
        { key: "at", label: "When", render: (r) => formatDateTime(r.at) },
        { key: "actor", label: "Actor" },
        { key: "action", label: "Action", render: (r) => <code>{r.action}</code> },
        { key: "target_type", label: "Target", render: (r) => (r.target_type ? `${r.target_type}${r.target_id ? ` · ${r.target_id.slice(0, 8)}` : ""}` : "—") },
        { key: "outcome", label: "Outcome", render: (r) => <StatusBadge status={r.outcome} /> },
        { key: "reason", label: "Reason" },
        { key: "request_id", label: "Request id", render: (r) => (r.request_id ? <code className="small">{r.request_id}</code> : "—") },
      ]}
    />
  );
}
